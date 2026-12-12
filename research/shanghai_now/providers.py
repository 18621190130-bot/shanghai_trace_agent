"""Bound the experiment at the transport and retain a credential-free ledger."""

from collections import Counter
from datetime import date, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from research.lab_maps import Maps
from research.providers import ToolCallingClient
from src.providers.amap.client import AmapClient
from src.providers.amap.walking import AmapWalkingProvider
from src.providers.amap.world import AmapPoiProvider

from .events import Source, normalize, source_rank, source_url, utcnow


LIMITS = {"search": (20, 40), "fetch": (40, 80), "model": (15, 30), "amap": (100, 200)}
PRICING = {
    "search_fetch": "https://api-docs.deepseek.com/guides/search/#billing",
    "model": "https://api-docs.deepseek.com/quick_start/pricing/",
    "estimation": "USD at published standalone-request prices and peak model token rates",
}


class ProviderError(RuntimeError):
    def __init__(self, code, http_status=None):
        super().__init__(code)
        self.code = code
        self.http_status = http_status


class BudgetReached(ProviderError):
    pass


def redact(value):
    keys = [os.environ.get(var, "").strip()
            for var in ("DEEPSEEK_API_KEY", "AMAP_WEB_SERVICE_KEY", "AMAP_API_KEY")]
    if isinstance(value, str):
        for key in keys:
            if key:
                value = value.replace(key, "[REDACTED]")
        return value
    if isinstance(value, dict):
        return {redact(key): redact(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


def token_usage(usage):
    prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
    complete = usage.get("completion_tokens", usage.get("output_tokens"))
    hit = usage.get("prompt_cache_hit_tokens", usage.get("cache_read_input_tokens"))
    miss = usage.get("prompt_cache_miss_tokens")
    if "cache_read_input_tokens" in usage and type(prompt) is int:
        miss = prompt + usage.get("cache_creation_input_tokens", 0)
        prompt = miss + hit
    return {key: val for key, val in dict(input_tokens=prompt, output_tokens=complete, cache_hit_tokens=hit,
                                          cache_miss_tokens=miss).items() if type(val) is int and val >= 0}


def estimate_tokens(model, usage):
    rates = {
        "deepseek-flash": (.006, .30, 1.2),
        "deepseek-v4-flash": (.006, .30, 1.2),
        "deepseek-v4-pro": (.044, 1.32, 3.96),
    }
    if model not in rates or not {"input_tokens", "output_tokens"} <= usage.keys():
        return None
    hit, miss, output = rates[model]
    cached = usage.get("cache_hit_tokens", 0)
    uncached = usage.get("cache_miss_tokens", max(0, usage["input_tokens"] - cached))
    return round((cached * hit + uncached * miss + usage["output_tokens"] * output) / 1_000_000, 9)


class Ledger:
    """One shared request budget, including retries and failed attempts."""

    def __init__(self, previous=(), *, limits=None):
        self.rows = list(previous)
        self.counts = Counter(row["kind"] for row in previous if row["attempted"])
        self.limits = LIMITS if limits is None else limits
        self.started_at = utcnow()

    def check(self, kind, units=1, reason=None):
        soft, hard = self.limits[kind]
        if self.counts[kind] + units > hard:
            raise BudgetReached("hard_budget_" + kind)
        if self.counts[kind] + units > soft and not reason:
            raise BudgetReached("soft_budget_" + kind)

    def add(self, stage, kind, provider, label, status, *, attempted=False, **metrics):
        self.rows.append(redact(dict(stage=stage, kind=kind, provider=provider, label=label,
                                     status=status, attempted=attempted, **metrics)))
        if attempted:
            self.counts[kind] += 1

    def run(self, stage, kind, provider, label, action, *, reason=None):
        try:
            self.check(kind, reason=reason)
        except BudgetReached as exc:
            self.add(stage, kind, provider, label, exc.code)
            raise
        extension = reason if self.counts[kind] >= self.limits[kind][0] else None
        if getattr(self, "reserve", None):
            self.reserve(self.rows, dict(stage=stage, kind=kind, provider=provider, label=label,
                                        status="interrupted", attempted=True))
        start = time.monotonic()
        try:
            result, metrics = action()
        except Exception as exc:
            self.add(stage, kind, provider, label, "error", attempted=True,
                     elapsed_s=round(time.monotonic() - start, 3), extension=extension,
                     error=getattr(exc, "code", type(exc).__name__),
                     http_status=getattr(exc, "http_status", None),
                     estimated_usd=0 if provider == "deepseek_standalone" and
                     getattr(exc, "http_status", None) is not None else None)
            raise
        self.add(stage, kind, provider, label, metrics.pop("status", "ok"), attempted=True,
                 elapsed_s=round(time.monotonic() - start, 3), extension=extension, **metrics)
        return result

    def snapshot(self):
        sections = {}
        for stage in sorted({row["stage"] for row in self.rows}):
            stage_totals = {}
            for kind in self.limits:
                rows = [row for row in self.rows if row["stage"] == stage and row["kind"] == kind]
                if not rows:
                    continue
                attempts = [row for row in rows if row["attempted"]]
                costs = [row["estimated_usd"] for row in attempts if row.get("estimated_usd") is not None]
                stage_totals[kind] = {
                    "requests": len(attempts), "successful": sum(row["status"] == "ok" for row in attempts),
                    "empty": sum(row["status"] == "empty" for row in attempts),
                    "failed": sum(row["status"] in ("error", "interrupted") for row in attempts),
                    "cache_hits": sum(row["status"] == "cache_hit" for row in rows),
                    "request_elapsed_s": round(sum(row.get("elapsed_s", 0) for row in attempts), 3),
                    "estimated_usd": round(sum(costs), 9) if costs else None,
                    "requests_with_unknown_cost": len(attempts) - len(costs),
                    "tokens": dict(sum((Counter(row.get("tokens", {})) for row in attempts), Counter())),
                }
            sections[stage] = stage_totals
        return {"limits": self.limits, "counts": dict(self.counts), "by_stage": sections,
                "pricing": PRICING, "actual_bill_usd": None, "entries": self.rows}


class NoForeignRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not source_url(newurl) or not source_rank(newurl) or urlsplit(newurl).scheme != "https":
            raise HTTPError(req.full_url, code, "publisher_redirect_rejected", headers, None)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PublicText(HTMLParser):
    """Small reader for official pages when the standalone Fetch API is unavailable."""
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "head"}
    BLOCK = {"p", "div", "br", "td", "li", "h1", "h2", "h3", "time", "tr", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skipping = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skipping.append(tag)
        if not self.skipping and tag in self.BLOCK:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if self.skipping and tag == self.skipping[-1]:
            self.skipping.pop()
        elif not self.skipping and tag in self.BLOCK:
            self.text.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.text.append(data)


def read_json(request):
    try:
        with urlopen(request, timeout=18) as response:
            payload = response.read(2_000_001)
            status = response.status
        if len(payload) > 2_000_000:
            raise ValueError()
        result = json.loads(payload)
        if not isinstance(result, dict):
            raise ValueError()
        return result, status
    except HTTPError as exc:
        exc.close()
        raise ProviderError("http_" + str(exc.code), exc.code) from None
    except (TimeoutError, URLError, OSError, ValueError):
        raise ProviderError("no_usable_response") from None


def publication(url, reported=None):
    values = [reported] if isinstance(reported, str) else []
    match = re.search(r"/(20\d\d)[-/]?(\d{2})[-/]?(\d{2})(?=[/a-z._-])", url, re.I)
    if match:
        values.append("-".join(match.groups()))
    for value in values:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            continue
    return None


class WebSources:
    def __init__(self, ledger):
        self.ledger = ledger
        self.key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        self.cache = {}

    def json(self, path, params, *, anthropic=False):
        headers = {"Content-Type": "application/json"}
        if anthropic:
            headers.update({"x-api-key": self.key, "anthropic-version": "2023-06-01"})
        else:
            headers["Authorization"] = "Bearer " + self.key
        return read_json(Request("https://api.deepseek.com" + path, json.dumps(params).encode(), headers))

    def standalone(self, kind, params, stage, label, reason=None):
        if not self.key:
            self.ledger.add(stage, kind, "deepseek_standalone", label, "missing_key")
            raise ProviderError("missing_deepseek_key")

        def request():
            payload, status = self.json("/v1/tools/" + kind, params)
            raw = payload.get("results" if kind == "search" else "content")
            usable = (isinstance(raw, list) and bool(raw) if kind == "search"
                      else isinstance(raw, str) and bool(raw.strip()))
            return redact(payload), dict(status="ok" if usable else "empty", http_status=status,
                                         estimated_usd=.00075 if usable else 0)

        for retry in range(2):
            try:
                return self.ledger.run(stage, kind, "deepseek_standalone", label, request, reason=reason)
            except ProviderError as exc:
                if retry or exc.http_status not in (408, 429, 500, 502, 503, 504):
                    raise
                time.sleep(1)

    def search(self, query, *, stage="collection", reason=None, count=8):
        cache_key = ("search", query, count)
        if cache_key in self.cache:
            self.ledger.add(stage, "search", "deepseek_standalone", query, "cache_hit")
            return self.cache[cache_key]
        payload = self.standalone("search", {"query": query, "count": count, "need_content": False},
                                  stage, query, reason)
        results = normalize_results(payload.get("results"), "deepseek_search")
        self.cache[cache_key] = results
        return results

    def fetch(self, lead, *, stage="collection", refresh=False, standalone=True, reason=None):
        url = lead["url"]
        if not source_rank(url):
            return None
        key = ("fetch", url)
        if not refresh and key in self.cache:
            self.ledger.add(stage, "fetch", self.cache[key].reading, url, "cache_hit")
            return self.cache[key]
        reading = "deepseek_fetch"
        payload = {}
        if standalone:
            try:
                payload = self.standalone("fetch", {"url": url}, stage, url, reason)
            except BudgetReached:
                raise
            except ProviderError:
                pass
        text = payload.get("content")
        if not isinstance(text, str) or not text.strip():
            reading = "public_http"
            text = self.public_page(url, stage, reason)
        if not text:
            return None
        text = clean_markdown(text)
        if not text:
            return None
        result = Source(url=url, title=payload.get("title") or lead.get("title") or urlsplit(url).hostname,
                        text=text[:24_000], retrieved_at=utcnow(), published_on=publication(url, lead.get("published")),
                        reading=reading, channels=lead["channels"], topics=lead.get("topics", []))
        self.cache[key] = result
        return result

    def public_page(self, url, stage, reason):
        if not source_rank(url) or urlsplit(url).scheme != "https":
            return None

        def request():
            try:
                req = Request(url, headers={"User-Agent": "TraceMate Shanghai Now (public event research)"})
                with build_opener(NoForeignRedirects()).open(req, timeout=8) as res:
                    if not source_rank(res.geturl()) or res.headers.get_content_type() not in ("text/html", "text/plain"):
                        return "", dict(status="empty", estimated_usd=0)
                    raw = res.read(800_001)
                    if len(raw) > 800_000:
                        raise ValueError()
                    text = raw.decode(res.headers.get_content_charset() or "utf-8", errors="replace")
                reader = PublicText()
                reader.feed(text)
                result = "".join(reader.text).strip()
                return redact(result), dict(status="ok" if result else "empty", estimated_usd=0)
            except HTTPError as exc:
                exc.close()
                raise ProviderError("http_" + str(exc.code), exc.code) from None
            except (ValueError, LookupError, TimeoutError, URLError, OSError):
                raise ProviderError("public_page_unreadable") from None

        try:
            return self.ledger.run(stage, "fetch", "public_http", url, request, reason=reason)
        except BudgetReached:
            raise
        except ProviderError:
            return None

    def hosted_probe(self, query, known_url):
        """Only the fallback capability probe. Count service usage from tool results."""
        stage = "probe"
        if not self.key:
            self.ledger.add(stage, "model", "deepseek_web_tools", "web_tools", "missing_key")
            return [], False, False
        if any(self.ledger.counts[kind] > 2 for kind in ("search", "fetch")):
            return [], False, False
        tool_names = ("deepseek_web_search", "deepseek_read_url")
        params = {"model": "deepseek-flash", "max_tokens": 320, "thinking": {"type": "disabled"},
                  "tools": [{"type": name, "name": name} for name in tool_names],
                  "messages": [{"role": "user", "content": f"Read {known_url}. Search the current web once for {query}. Give source links."}]}

        def request():
            payload, status = self.json("/anthropic/v1/messages", params, anthropic=True)
            tokens = token_usage(payload.get("usage", {}))
            return payload, dict(http_status=status, tokens=tokens, estimated_usd=estimate_tokens("deepseek-flash", tokens))

        result = self.ledger.run(stage, "model", "deepseek_web_tools", "official_web_tools", request)
        pages, search_found, fetch_found = [], False, False
        usage = result.get("usage", {}).get("server_tool_use", {})
        for block in result.get("content", []):
            rows = block.get("content")
            if block.get("type") == "web_search_tool_result":
                if isinstance(rows, list):
                    search_found |= bool(rows)
                    pages.extend(normalize_results(rows, "deepseek_web_tools"))
            if block.get("type") == "web_fetch_tool_result" and isinstance(rows, dict):
                document = rows.get("content", {}).get("source", {})
                fetch_found |= bool(document.get("data"))
                if rows.get("url"):
                    pages.extend(normalize_results([rows], "deepseek_web_tools"))
        for kind, detected in (("search", search_found), ("fetch", fetch_found)):
            count = usage.get("tool_" + kind)
            if type(count) is not int:
                count = usage.get("web_" + kind + "_requests", int(detected))
            for _ in range(count):
                self.ledger.add(stage, kind, "deepseek_web_tools", "service_tool", "ok",
                                attempted=True, estimated_usd=0)
        return pages, search_found, fetch_found


def clean_markdown(value):
    value = re.sub(r"!\[[^\]]*\]\([^\n)]*\)", "", value)
    value = re.sub(r"\[([^\]\n]+)\]\(https?://[^\s)]*\)", r"\1", value)
    return "\n".join(normalize(line.strip("#* ")) for line in value.splitlines() if normalize(line.strip("#* ")))


def normalize_results(rows, channel):
    if not isinstance(rows, list):
        return []
    seen = {}
    for row in rows:
        url = source_url(row.get("url")) if isinstance(row, dict) else None
        if url and url not in seen:
            seen[url] = dict(url=url, title=redact(str(row.get("title") or ""))[:240], channels=[channel],
                             published=row.get("page_age") or row.get("published_at") or row.get("date"))
    return list(seen.values())


class MeteredModel(ToolCallingClient):
    def __init__(self, ledger):
        self.ledger = ledger
        self.stage = "collection"
        self.label = "structured_output"
        self.reason = None
        self.last_tool_calls = None

    def complete(self, messages, tools):
        self.last_tool_calls = None
        if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
            self.ledger.add(self.stage, "model", "deepseek", self.label, "missing_key")
            raise ProviderError("missing_deepseek_key")

        def request():
            reply, usage = super(MeteredModel, self).complete(messages, tools)
            self.last_tool_calls = redact(reply.get("tool_calls") or [])
            tokens = token_usage(usage)
            model = os.environ.get("DEEPSEEK_MODEL") or "deepseek-flash"
            return (redact(reply), usage), dict(tokens=tokens, model=model, estimated_usd=estimate_tokens(model, tokens))

        return self.ledger.run(self.stage, "model", "deepseek", self.label, request, reason=self.reason)


class MeteredAmap(AmapClient):
    def __init__(self, ledger):
        super().__init__(timeout_s=8)
        # Match the project's local launcher without changing its configuration.
        self._key = self._key or os.environ.get("AMAP_API_KEY", "").strip()
        self.ledger = ledger
        self.reason = None

    def get(self, path, params):
        if not self._key:
            self.ledger.add("routing", "amap", "amap", path, "missing_key")
            raise ProviderError("missing_amap_key")

        def request():
            return super(MeteredAmap, self).get(path, params), {}

        return self.ledger.run("routing", "amap", "amap", path, request, reason=self.reason)


class ExperimentMaps(Maps):
    """Use the existing map adapter, or read normalized records during replay."""
    # Inherit Maps.fields to retain POI photos from the same verification requests.

    def __init__(self, ledger, records=None, *, previous=()):
        self.ledger = ledger
        self.replaying = records is not None
        self.records = ({key: row for key, row in dict(previous).items() if not row.get("unverified")}
                        if records is None else records)
        self.calls = 0
        self.client = MeteredAmap(ledger) if not self.replaying else None
        self.walking = AmapWalkingProvider(self.client)
        self.poi = AmapPoiProvider(self.client)

    def _operation(self, name, args, fn, miss, *, cache_when=bool):
        key = sha256(json.dumps([name, args], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if key in self.records:
            self.ledger.add("routing", "amap", "amap", name, "cache_hit")
            return self.records[key]["result"]
        if self.replaying:
            # Missing data is never substituted with network or estimates.
            self.ledger.add("routing", "amap", "amap", name, "replay_miss")
            return miss
        result = redact(fn())
        # Record misses too so that replay can reconstruct the same choices.
        self.records[key] = {"operation": name, "arguments": args, "result": result}
        if not cache_when(result):
            self.records[key]["unverified"] = True
        if getattr(self, "checkpoint", None):
            self.checkpoint()
        return result

    def search(self, name):
        return self._operation("search", name, lambda: super(ExperimentMaps, self).search(name), [])

    def normalize(self, raw):
        result = super().normalize(raw)
        if result:
            result["district"] = raw.get("adname")
        return result

    def detail(self, pid):
        return self._operation("detail", pid, lambda: super(ExperimentMaps, self).detail(pid), None)

    def search_around(self, origin, **params):
        return self._operation("search_around", [origin, params],
                               lambda: super(ExperimentMaps, self).search_around(origin, **params), [])

    def walk(self, a, b):
        return self._operation("walk", [a, b], lambda: super(ExperimentMaps, self).walk(a, b),
                               {"status": "unknown", "polyline": []},
                               cache_when=lambda row: row.get("status") == "verified")
