"""Standalone Phase 1 collection, Phase 2 generation, and offline replay."""

from collections import Counter
from datetime import datetime, timedelta
import re
import time

from research.lab_ai import AI
from research.lab_domain import digest

from .events import (BUND, CLOSURE, publisher_id, Claim, Claims, SHANGHAI, Source, date_mentions, event_key, identity,
                     normalize, reconcile, source_rank, source_url, utcnow, window_days)
from .providers import BudgetReached, ExperimentMaps, Ledger, MeteredModel, ProviderError, WebSources, publication
from .routes import Draft, Drafts, PlacePool, select_routes, validate_draft


SCHEMA_VERSION = 1
PROBE_URL = "https://api-docs.deepseek.com/guides/search/"
EXTRACT = """从公开活动正文提取适合上海 City Walk 的真实当季活动。JSON 使用简体中文。
每个事实的 citations 只可引用下面给出的 source_id 和实际正文中连续的短原文（最多260字，可跨相邻行）。
同一活动可以从多份正文合并事实。来源之间有关键差异时，为每种有依据的方案分别记录，不选猜测。
名称写正文中的正式中文名。外滩源德式圣诞集市统一为外滩源暖冬嘉年华。北外滩宝莱纳是另一活动。
venue.name 必须是正文的举办地，不是活动名。district 写行政区全称，address 仅录有证据的门牌。
若活动本身公布了两条道路交叉处为市集位置，设 kind 为 area，junction 列出两条真实道路，不设虚构入口。
若主办方明确指示访客从一个命名入口进入，可设置 entrance 并引用它。具体活动页优先；只有活动页明确+该活动是正常开放的展览，且没有单独时段时，才可引用场馆官网参观指南作为常规开放表，须另有展期及票务证据。
dates 用 ISO 日期，证据必须支持年份、月、日。只给即日起/月底但无明确日期的保留缺失，不自行用发布日期代替开幕日。
schedule.weekly 逐规则填 weekdays（周一、周二、周三、周四、周五、周六、周日）和 HH:MM。不同日型拆开；跨日安排拆为分日规则。
每条时段的引文应同时包含相对应的日型与时间。日期特例写在 overrides，闭场覆盖用空数组。明确最后入场须填写 last_entry。
售票但未写是否强制预约时 reservation=check_availability。只有明确不需要预约才写 not_required。
features 只写有正文依据的具体体验。遇到证据缺失用空数组或 null，保留候选。刊物、地图报告和搜索摘要+不能作为页面证据。不要生成坐标、营业时间、票价或 URL。"""

PRODUCT_EXTRACTION = """
每批至多4个活动。官方已在展的展览若写“展期：即日起至年月日”，请保留含展期与完整截止日的 dates 引文，dates 值留空。优先有明确起止、地点、开放时段或入场方式，且在窗口内能体验的候选。已在举办的也要提取。
不要把无正式活动的景观作为活动。活动名称使用原文，不翻译或自行补全。保留短而连续的原文，避免跨表格拼接。
正式展览的场馆通用票务须有明确适用依据。活动时段只公布具体日期时按 overrides 填写，不能将特定日延伸到每周。
免费或购票有依据但预约未说明时用 check_availability。缺特色不阻断，不能编造。"""

DRAFT = """根据现场活动和已返回的 TraceMate／高德候选，先构思主题体验的开场、活动和收束，再输出 1–2 条城市步行草案。
目的地只能引用候选 place_id，且必须包含唯一 event_anchor，停留至少20分钟。3–7 个互不重复的节点。
优先串起自建地点与动态发现地点，用免费公开街道和外部观赏点承接活动，禁止假设其他馆、店或公园届时开放。
优先选择接近单向的一条线，避免回头。以高德实际步行约 2–5 公里和总体验 120–180 分钟为目标。
每个节点写具体、可执行且互不相同的体验，引导用户观察、对照或展开活动主题。描述用简体中文，标题同时提供中英两种。
站内开放表、门票、预约以给定活动证据为准。不能保证票量和排队时间。不要写未经证实的节日布置、演出或商家营业承诺。
建议出发用上海时区 HH:MM。给 T、W、A、E 各0-100分和具体证据说明，T衡量近期开幕/季节，W初评连贯及探索性，
A衡量有证据的吸引力与全程主题，E衡量限时性或难以替代的体验。最终距离时间由高德实测，草案不填写。
修订时根据反馈更换未核验点、减少折返或改正步行长度。未入选的候选可以作为替代。"""


def query_plan(base, product=False):
    first, last = window_days(base)[::13]
    month = f"{first.year}年{first.month}月" + (f"到{last.month}月" if first.month != last.month else "")
    span = f"{first.month}月{first.day}日至{last.month}月{last.day}日"
    special = [
        ("城市热点", f"{month} 上海 近期 热门 打卡 排队 人气 节庆 市集 活动 开放时间"),
        ("街区", f"{month} {span} 上海 街区 限时 热门 活动 首展 灯会 人流"),
    ] if product else [
        ("外滩源", f"{month} 外滩源 暖冬嘉年华 德式圣诞市集 圆明园路 日期 开放时间 购票"),
        ("外滩源", f"{base.year} Christkindlmarkt on the Bund Shanghai hours tickets 外滩源"),
    ]
    if product:
        special.extend([
            ("购票活动", f"{month} 上海 限时 市集 节日 门票 入场时间 营业时间 购票攻略"),
            ("街区文化", f"{month} 上海 活动日期 每日 开放时间 免费入场 街区 灯光"),
            ("场馆专题", f"{month} 上海 艺术展 展期 开放时间 门票 周一闭馆 预约 上海美术馆"),
        ])
    return special + [
        ("节庆", f"{month} {span} 上海文旅 文旅活动 节庆 活动时间 site:meet-in-shanghai.net OR site:shanghai.gov.cn"),
        ("市集", f"{month} {span} 上海 市集 周末 开放时间 虹口 黄浦 徐汇 普陀"),
        ("展览", f"{month} 上海 近期 美术馆 展览 开幕 西岸 浦东 上海 文旅"),
        ("博物馆", f"{month} {span} 上海 博物馆 展览 自然 设计 文博 开放 预约"),
        ("快闪", f"{month} {span} 上海 快闪 沉浸 艺术装置 静安 长宁 杨浦 开放安排"),
        ("时令景观", f"{month} {span} 上海 时令景观 花展 落羽杉 绿化 上海 青浦 闵行 松江"),
        ("演出", f"{month} {span} 上海 街区 公益演出 文化活动 场次 徐汇 杨浦 虹口"),
        ("文旅", f"{month} {span} guides events Shanghai exhibition festival market site:english.shanghai.gov.cn"),
        ("公园", f"{month} 上海 公园 时令 展览 展期 开放时间 预约 site:lhsr.sh.gov.cn"),
    ]


def group_leads(materials):
    for group in materials.get("groups", []):
        label = group["label"]
        for raw in group.get("sources", []):
            url = source_url(raw["url"])
            if not url or not source_rank(url):
                continue
            yield label, {**raw, "url": url, "channels": ["manual_public"], "topics": [label]}


def manual_excerpt(lead, now):
    """A dated operator extract used only when a public page cannot be read."""
    if not lead.get("excerpt") or not lead.get("read_at"):
        return None
    read_at = datetime.fromisoformat(lead["read_at"])
    if read_at.utcoffset() is None or read_at.astimezone(SHANGHAI).date() != now.astimezone(SHANGHAI).date():
        return None
    return Source(url=lead["url"], channels=["manual_public"], topics=lead["topics"], reading="manual_excerpt",
                  retrieved_at=read_at, text=lead["excerpt"], title=lead.get("title") or lead["url"],
                  published_on=publication(lead["url"], lead.get("published")))


class Experiment:
    product = False
    def __init__(self, base, *, materials=None, capture=None, replay=False, checkpoint=None, limits=None):
        self.base = base
        self.materials = materials or {}
        self.replay = replay
        self.captured = capture or {}
        self.now = datetime.fromisoformat(self.captured["as_of"]) if replay else utcnow()
        self.ledger = Ledger(self.captured.get("ledger", []) if not replay else (), limits=limits)
        self.web = WebSources(self.ledger)
        self.model = MeteredModel(self.ledger)
        self.ai = AI(self.model)
        self.ai_state = {"usage": []}
        self.sources = {}
        for row in self.captured.get("sources", []):
            source = Source.model_validate(row)
            self.sources[source.id] = source
        self.leads = self.captured.get("leads", {})
        self.claims = [Claim.model_validate(raw) for raw in self.captured.get("claims", [])]
        self.probes = self.captured.get("probes", {})
        self.collection = self.captured.get("collection", {})
        self.rechecks = self.captured.get("rechecks", {})
        self.drafts = self.captured.get("drafts", {})
        same_run = (self.captured and
                    0 <= (self.now - datetime.fromisoformat(self.captured["as_of"])).total_seconds() < 3600)
        map_records = self.captured.get("map_records", {})
        self.maps = ExperimentMaps(self.ledger, records=map_records if replay else None,
                                   previous=map_records if same_run else ())
        self.checkpoint = checkpoint
        self.stage_times = dict(self.captured.get("stage_elapsed_s", {})) if not replay else {}

    def save_progress(self):
        if self.checkpoint and not self.replay:
            self.checkpoint(self.capture())

    def structured(self, stage, label, model, payload, instruction, reason=None):
        self.model.stage, self.model.label, self.model.reason = stage, label, reason
        try:
            return self.ai.structured(self.ai_state, label, model, payload, instruction)
        except (RuntimeError, ValueError) as exc:
            code = getattr(exc, "code", None) or str(exc)
            return {"reason": code if re.fullmatch(r"[a-zA-Z0-9_]+", code) else type(exc).__name__}

    def probe(self):
        started = time.monotonic()
        query = query_plan(self.base, self.product)[0][1]
        rows = []
        for kind, params in [("search", {"query": query, "count": 3, "need_content": False}),
                             ("fetch", {"url": PROBE_URL})]:
            try:
                result = self.web.standalone(kind, params, "probe", kind)
                key = "results" if kind == "search" else "content"
                self.probes[kind] = {"usable": bool(result.get(key)), "http_status": 200}
                if kind == "search" and result.get(key):
                    from .providers import normalize_results
                    rows = normalize_results(result[key], "deepseek_search")
            except ProviderError as exc:
                self.probes[kind] = {"usable": False, "error": exc.code, "http_status": exc.http_status}
        if not all(self.probes[kind]["usable"] for kind in ("search", "fetch")):
            try:
                leads, searched, fetched = self.web.hosted_probe(query, PROBE_URL)
                self.probes["official_web_tools"] = {"search_usable": searched, "fetch_usable": fetched}
                rows.extend(leads)
            except ProviderError as exc:
                self.probes["official_web_tools"] = {"error": exc.code, "http_status": exc.http_status}
        for row in rows:
            self.merge_lead(row, "城市热点" if self.product else "外滩源")
        self.stage_times["probe"] = round(time.monotonic() - started, 3)

    def merge_lead(self, row, topic):
        stored = self.leads.setdefault(row["url"], dict(row, topics=[]))
        stored["topics"] = list(dict.fromkeys([*stored["topics"], topic]))
        stored["channels"] = sorted(set(stored["channels"]) | set(row["channels"]))
        for field in ("published", "title", "excerpt", "read_at"):
            if not stored.get(field) and row.get(field):
                stored[field] = row[field]

    def collect(self):
        started = time.monotonic()
        standalone = self.probes.get("fetch", {}).get("usable", False)
        searches = []
        for label, row in group_leads(self.materials):
            self.merge_lead(row, label)
        if self.probes.get("search", {}).get("usable"):
            for topic, query in query_plan(self.base, self.product):
                if query in self.collection.get("searched", []):
                    continue
                try:
                    results = self.web.search(query)
                except ProviderError as exc:
                    searches.append(dict(topic=topic, query=query, error=exc.code))
                    continue
                for row in results:
                    self.merge_lead(row, topic)
                self.collection.setdefault("searched", []).append(query)
                self.save_progress()
                searches.append(dict(topic=topic, query=query, results=len(results),
                                     supported_publishers=sum(bool(source_rank(r["url"])) for r in results)))
        captured_groups = []
        selected = {}
        manual_urls = {row["url"] for _, row in group_leads(self.materials)}
        for label, _ in group_leads(self.materials):
            # Preserve the hand-reviewed public fallback groups as source
            # candidates even if the API surfaced none of their URLs.
            if label not in captured_groups:
                captured_groups.append(label)
        for row in self.leads.values():
            if row["url"] in manual_urls:
                selected[row["url"]] = row
        topics = list(dict.fromkeys(topic for topic, _ in query_plan(self.base, self.product)))
        def priority(row):
            title = row.get("title") or ""
            stale = self.product and bool(re.search(r"20\d{2}年", title)) and not any(
                str(year) in title for year in (self.base.year, window_days(self.base)[-1].year))
            helpful = self.product and bool(re.search("门票|入场|时间|攻略|预约|指南|开放|tickets|hours", title, re.I))
            return stale, -source_rank(row["url"]), not helpful, row.get("published") is None

        for index in range(2):
            for topic in topics:
                ranked = sorted((row for row in self.leads.values()
                                 if topic in row["topics"] and row["url"] not in selected and source_rank(row["url"])),
                                key=priority)
                if ranked and len(selected) < (28 if index == 0 else 33):
                    selected[ranked[0]["url"]] = ranked[0]
        for row in selected.values():
            if any(s.url == row["url"] for s in self.sources.values()):
                continue
            reason = "重点材料仍需正文核对" if row["url"] in manual_urls or "外滩源" in row["topics"] else None
            try:
                source = self.web.fetch(row, standalone=standalone, reason=reason)
            except BudgetReached:
                source = None
            source = source or manual_excerpt(row, utcnow())
            if source:
                self.sources[source.id] = source
                self.save_progress()
        self.collection.update({
            "queries": searches, "planned_topics": topics,
            "search_result_urls": sum("deepseek_search" in lead["channels"] for lead in self.leads.values()),
            "trusted_search_result_urls": sum("deepseek_search" in lead["channels"] and bool(source_rank(lead["url"]))
                                              for lead in self.leads.values()),
            "selected_urls": len(selected),
        })
        self.stage_times["collection"] = round(time.monotonic() - started, 3)
        self.save_progress()

        started = time.monotonic()
        used = set()
        batches = []
        for label in captured_groups:
            sources = [source for source in self.sources.values() if label in source.topics and source.url in manual_urls]
            if sources:
                batches.append((label, sources[:5]))
                used.update(source.id for source in sources)
        for topic in topics:
            sources = [source for source in self.sources.values() if topic in source.topics and source.id not in used]
            if sources:
                batches.append((topic, sources[:4]))
                used.update(source.id for source in sources[:4])
        if self.product:
            # Spend the shared model budget on pages, not one call per search label.
            pages = list({s.id: s for _, group in batches for s in group}.values())
            batches = [("上海近期活动", pages[i:i+3]) for i in range(0, len(pages), 3)]
        for label, sources in batches:
            if any(batch["source_ids"] == [s.id for s in sources] for batch in self.collection.get("extraction_batches", [])):
                continue
            rows = [{"source_id": s.id, "url": s.url, "title": s.title, "published_on": s.published_on.isoformat()
                     if s.published_on else None, "page_text": s.text[:9800]} for s in sources]
            result = self.structured("extraction", "record_events", Claims,
                                     {"as_of": self.base.isoformat(), "focus": label, "sources": rows,
                                      "window_end": window_days(self.base)[-1].isoformat()},
                                     EXTRACT + (PRODUCT_EXTRACTION if self.product else ""),
                                     reason="外滩源及已定位备选来源尚需核验" if label in captured_groups else None)
            if isinstance(result, Claims):
                self.claims.extend(result.events)
            else:
                self.collection.setdefault("extraction_errors", []).append({
                    "topic": label, "source_ids": [s.id for s in sources], **result})
                if self.product and result.get("reason") not in ("soft_budget_model", "hard_budget_model"):
                    self.save_progress()
                    continue
            self.collection.setdefault("extraction_batches", []).append({"topic": label, "source_ids": [s.id for s in sources]})
            self.save_progress()
        self.claims.extend(Claim.model_validate(raw) for raw in self.materials.get("reviewed_claims", []))
        self.collection["reviewed_claims_imported"] = len(self.materials.get("reviewed_claims", []))
        if not self.product or len(self.collection.get("extraction_batches", [])) >= len(batches):
            self.stage_times["extraction"] = round(time.monotonic() - started, 3)
        self.now = utcnow()
        self.save_progress()

    def supplement(self):
        """Import field review and any additional public URLs against the original budget."""
        started = time.monotonic()
        standalone = self.probes.get("fetch", {}).get("usable", False)
        have = {source.url for source in self.sources.values()}
        for label, lead in group_leads(self.materials):
            self.merge_lead(lead, label)
            if lead["url"] not in have:
                try:
                    source = self.web.fetch(self.leads[lead["url"]], stage="supplement", standalone=standalone,
                                            reason="核对已提取活动的开放、入场或地点细节")
                except BudgetReached:
                    source = None
                source = source or manual_excerpt(lead, utcnow())
                if source:
                    have.add(source.url)
                    self.sources[source.id] = source
        imported = [Claim.model_validate(raw) for raw in self.materials.get("reviewed_claims", [])]
        previous = {claim.model_dump_json() for claim in self.claims}
        new = [claim for claim in imported if claim.model_dump_json() not in previous]
        self.claims.extend(new)
        self.collection["reviewed_claims_imported"] = self.collection.get("reviewed_claims_imported", 0) + len(new)
        self.collection["review_notes"] = self.materials.get("review_notes", [])
        self.stage_times["supplement"] = round(self.stage_times.get("supplement", 0) + time.monotonic() - started, 3)
        self.now = utcnow()
        self.save_progress()

    def review(self, event):
        """Refresh the factual pages and search for a credible same-event change."""
        if self.replay:
            return self.rechecks.get(event.id, {"status": "missing_replay_recheck"})
        started = time.monotonic()
        signature = review_signature(event)
        previous = self.rechecks.get(event.id)
        if (previous and previous["status"] == "confirmed" and previous.get("evidence_signature") == signature and
                timedelta() <= utcnow() - datetime.fromisoformat(previous["checked_at"]) <= timedelta(minutes=30)):
            self.ledger.add("recheck", "fetch", "review", event.name, "cache_hit")
            return previous
        changes = []
        seen = set()
        refs_by_id = {}
        standalone = self.probes.get("fetch", {}).get("usable", False)
        seasonal = getattr(event, "anchor_role", None) == "seasonal_anchor"
        name_to_check = event.venue.name if seasonal else event.name
        relevant_since = event.observed_on if seasonal else event.dates.starts.replace(day=1)
        reason = "合格候选导出前复核日期、开放和票务"
        fields = ("venue", "observation", "observed_date", "hours", "access", "admission", "end") if seasonal else (
            "name", "venue", "dates", "hours", "admission", "features", "venue_closure")
        for field in fields:
            for ref in event.citations.get(field, []):
                refs_by_id.setdefault(ref.source_id, []).append(ref.quote)
        pages = []
        for sid, quotes in refs_by_id.items():
            source = self.sources[sid]
            lead = self.leads.get(source.url, {"url": source.url, "title": source.title, "channels": source.channels})
            try:
                page = self.web.fetch(lead, stage="recheck", refresh=True, standalone=standalone, reason=reason)
            except BudgetReached as exc:
                changes.append({"reason": exc.code, "source_id": sid})
                continue
            # Same-day manual excerpts are an explicit, reviewable fallback.
            if not page and source.reading == "manual_excerpt":
                page = manual_excerpt(lead, utcnow())
            if page and self.product:
                if page.published_on is None:
                    page.published_on = source.published_on
                self.sources[sid] = page
            if not page or any(normalize(quote) not in normalize(page.text) for quote in quotes):
                issue = ("changed_primary_evidence" if page else "unreadable_primary_evidence") if self.product else "unreadable_or_changed_primary_evidence"
                changes.append({"reason": issue, "source_id": sid})
                continue
            pages.append({"source_id": sid, "reading": page.reading, "retrieved_at": page.retrieved_at.isoformat()})
            seen.add(page.url)
            if matches_closure(name_to_check, page.text, page.title) and not known_venue_closure(event, page):
                changes.append({"reason": "closure_or_schedule_change", "source_id": sid})
        search_status = "not_available"
        if self.probes.get("search", {}).get("usable"):
            day = self.now.astimezone(SHANGHAI).date()
            try:
                suffix = "临时闭园 暂停开放 观赏期结束 最新" if seasonal else "取消 改期 暂停 临时关闭 最新"
                hits = self.web.search(f"{day.year} {name_to_check[:65]} 上海 {suffix}",
                                       stage="recheck", reason=reason, count=5)
                search_status = "searched"
            except ProviderError as exc:
                hits = []
                search_status = exc.code
            for hit in hits:
                url = hit["url"]
                if url in seen or source_rank(url) < 2 or not matches_closure(name_to_check, hit["title"], hit["title"]):
                    continue
                published = publication(url, hit.get("published"))
                if published and published < relevant_since:
                    continue
                try:
                    notice = self.web.fetch(hit, stage="recheck", standalone=standalone, reason=reason)
                except BudgetReached:
                    notice = None
                # A credible, matching notice we can't read leaves the event pending.
                if not notice or (matches_closure(name_to_check, notice.text, notice.title) and
                                  not known_venue_closure(event, notice)):
                    if notice:
                        self.sources[notice.id] = notice
                    changes.append({"reason": "possible_cancellation_notice", "url": url, "readable": bool(notice)})
        result = {"status": "pending" if changes else "confirmed", "pages": pages,
                  "changes": changes, "notice_search": search_status, "checked_at": utcnow().isoformat(),
                  "evidence_signature": signature}
        self.rechecks[event.id] = result
        self.stage_times["recheck"] = round(self.stage_times.get("recheck", 0) + time.monotonic() - started, 3)
        return result

    def generate(self):
        started = time.monotonic()
        if not self.replay:
            self.now = utcnow()
        events, rejections = reconcile(self.claims, self.sources, self.base, self.now)
        if self.product:
            events = [ev for ev in events if not getattr(self, "existing", lambda _: False)(ev)]
        pool = PlacePool(self.maps)
        complete = []
        attempted = set()
        district, themes = Counter(), Counter()
        for _ in range(min(9, len(events))):
            event = min((ev for ev in events if ev.id not in attempted), key=lambda row: (
                -self.attention(row) if self.product else row.name != BUND, district[row.district], themes[row.category], row.dates.ends,
                abs((row.dates.starts - self.base).days), row.id))
            if len({row["event_id"] for row in complete}) >= 5:
                break
            attempted.add(event.id)
            district[event.district] += 1
            themes[event.category] += 1
            manual = next((group for group in self.materials.get("groups", [])
                           if event_key(group.get("event_name", group["label"])) == event_key(event.name)), {})
            if self.maps.client:
                self.maps.client.reason = "活动证据已通过，补齐候选步行和入口验证"
            try:
                anchor = pool.anchor(event)
                if not anchor:
                    rejections.append({"event": event.name, "reason": "venue_identity_or_entrance_unverified"})
                    continue
                event.place_id = anchor
                candidates = pool.nearby(event, anchor, manual.get("map_terms", []), autonomous=self.product)
                if len(candidates) < 2:
                    rejections.append({"event": event.name, "reason": "too_few_candidate_places"})
                    continue
                proposals, failures = self.propose(event, pool, candidates, manual)
                if not proposals:
                    rejections.append({"event": event.name, "reason": "no_verified_route_draft", "details": failures})
                    continue
                checked = self.review(event)
                if checked["status"] != "confirmed":
                    rejections.append({"event": event.name, "reason": "pre_export_recheck_failed",
                                       "details": checked.get("changes", [checked["status"]])})
                    continue
                # A slow recheck must not return starts in the past. During
                # replay apply the cutoff recorded by the original run.
                for route in proposals:
                    cutoff = datetime.fromisoformat(checked["checked_at"])
                    keep_future_slots(route, cutoff if self.replay else max(cutoff, utcnow()))
                complete.extend(route for route in proposals if route["experience_slots"])
                if not any(route["experience_slots"] for route in proposals):
                    rejections.append({"event": event.name, "reason": "no_future_start_after_recheck"})
            except (ProviderError, ValueError) as exc:
                rejections.append({"event": event.name, "reason": getattr(exc, "code", "provider_or_evidence_invalid")})
            finally:
                self.save_progress()
        if any(event.id not in attempted for event in events):
            rejections.extend({"event": event.name, "reason": "route_trial_limit"} for event in events if event.id not in attempted)
        self.stage_times["routing"] = round(self.stage_times.get("routing", 0) + time.monotonic() - started, 3)
        selected = complete if self.product else select_routes(complete, events)
        return self.report(events, rejections, selected, pool.places, "complete")

    def attention(self, event):
        return len(recent_coverage(event, self.sources, self.base))

    def propose(self, event, pool, candidates, manual, *, rounds_limit=None):
        anchor = event.place_id
        failures = []
        payload = {
            "event": event.model_dump(mode="json", exclude={"citations"}),
            "anchor": pool.places[anchor],
            "editorial_hint": manual.get("route_hint"),
            "verified_source_links": sorted({self.sources[ref.source_id].url for refs in event.citations.values() for ref in refs}),
            "candidates": [{k: value for k, value in row.items() if k != "row"} for row in candidates.values()],
        }
        qualified = []
        trials = self.drafts.setdefault(event.id, [])
        anchor_role = getattr(event, "anchor_role", "event_anchor")
        instruction = DRAFT.replace("event_anchor", anchor_role)
        if self.product:
            instruction = instruction.replace("以高德实际步行约 2–5 公里和总体验 120–180 分钟为目标。",
                                              "按叙事和步行连贯性确定长度。节点体验只估计必要停留，短路线不为凑距离加点。")
            instruction += "\n中文标题像上海本地城市杂志的小标题，简短好记，点出街区或主题。中文简介用一至两句写清去哪里、看什么、为什么此刻值得去。每站写具体可体验的细节，像本地朋友介绍街巷，不逐站布置观察任务。避免直译、重复句式、宣传套话和内部核验术语。仅写已有证据支持的内容，不虚构活动、开放条件或历史。只提交一条最优草案，使用3至5站。每站 role 只可用 setting、transition、closing 或唯一的活动角色。preferred_start 要用两位小时和两位分钟。T W A E 各为含 value 和 basis 的对象。每站英文控制在160字符以内。anchor_separation_m 仅为筛选参考，优先同岸、步行紧凑的街区组合。若此前实测绕行过长必须更换远端节点。小心江河阻隔。同时提供 description_en 和每一站的 experience_en，英文包含同一站的可执行体验。"
        if self.product and anchor_role == "event_anchor" and not event.features:
            instruction += "缺少特色细节。只使用已核实的活动名称、类别、地点与沿途节点，不补写节目、展品或现场内容。"
        if anchor_role == "seasonal_anchor":
            instruction += "\n以已核实的观赏范围与当前景观状态为主题。用日间时段，避免捏造花期、峰值、门票、活动或园区内部步行距离。"
            if self.product:
                instruction += ("必须同时选择 urban_companion=true 的独立城市节点，例如街道、建筑外观或文化空间的公共外缘。"
                                "不要只沿公园内部换点。让季节景观与街区生活形成前后联系，锚点可以在途中。")
        # A live continuation first reuses the retained proposals and map
        # results. Allow a single new revision when those proposals fall short.
        new_rounds = rounds_limit if rounds_limit is not None else (1 if trials else 2)
        rounds = [*trials, *([] if self.replay else [None] * new_rounds)]
        for entry in rounds:
            if entry is not None:
                drafts = [Draft.model_validate(row) for row in entry]
            else:
                if any("体验长度超出本轮半日目标范围" not in row["limitations"] for row in qualified):
                    break
                if self.product:
                    blocked = {f["place_id"] for f in failures if f.get("reason") in
                               ("walking_endpoint_unverified", "unverified_companion", "segment_endpoint_unverified")}
                    payload["candidates"] = [c for c in payload["candidates"] if c["place_id"] not in blocked]
                    if len(payload["candidates"]) < 2:
                        break
                payload["previous_attempt"] = failures
                result = self.structured("drafting", "propose_walks", Drafts, payload, instruction,
                                         reason="重点活动或完整候选需要修订步行方案")
                if not isinstance(result, Drafts):
                    failures.append(result)
                    break
                drafts = result.routes
                trials.append([draft.model_dump(mode="json") for draft in drafts])
                self.save_progress()
            for draft in drafts:
                route, failure = validate_draft(event, draft, pool, anchor, candidates, self.base, self.now, product=self.product)
                if route:
                    qualified.append(route)
                    if "体验长度超出本轮半日目标范围" in route["limitations"]:
                        failures.append({"reason": "adjust_to_half_day_target", "actual_walking_m": route["walking_distance_m"],
                                         "actual_experience_minutes": route["experience_minutes"], "nodes": route["nodes"]})
                else:
                    if self.product and failure.get("reason") == "theme_or_walk_quality_too_low":
                        failure["rejected_sequence"] = [s.place_id for s in draft.stops]
                    failures.append(failure)
        in_profile = [row for row in qualified if "体验长度超出本轮半日目标范围" not in row["limitations"]]
        return in_profile or qualified, failures

    def report(self, events=(), rejections=(), routes=(), places=None, stage="probe"):
        sources = {sid: meta.model_dump(mode="json", exclude={"text"}) | {"publisher_rank": source_rank(meta.url)}
                   for sid, meta in self.sources.items()}
        automatic = {"deepseek_search", "deepseek_web_tools"}
        def event_automatic(event):
            return all(any(automatic.intersection(sources[ref.source_id]["channels"]) for ref in event.citations[field])
                       for field in ("venue", "dates", "hours", "admission"))
        return {
            "schema_version": SCHEMA_VERSION, "mode": "historical_replay" if self.replay else "live_experiment",
            "stage": stage, "as_of": self.now.astimezone(SHANGHAI).isoformat(),
            "date_window": [self.base.isoformat(), window_days(self.base)[-1].isoformat()],
            "target": {"routes": [3, 5], "met": len(routes) >= 3, "bund_included":
                       any(event.place_id and event.name == BUND and any(r["event_id"] == event.id for r in routes) for event in events)},
            "probes": self.probes, "collection": self.collection, "sources": sources,
            "coverage": {"readable_pages": len(sources),
                         "publisher_pages": dict(Counter(url_host(row.url) for row in self.sources.values())),
                         "phase1_verified_by_category": dict(Counter(event.category for event in events)),
                         "phase1_verified_by_district": dict(Counter(event.district for event in events)),
                         "phase1_with_automatic_sources": sum(event_automatic(event) for event in events),
                         "phase1_using_manual_source_evidence": sum(
                             any("manual_public" in sources[ref.source_id]["channels"] for refs in event.citations.values() for ref in refs)
                             for event in events)},
            "events": [event.model_dump(mode="json") for event in events], "places": places or {},
            "routes": routes, "pending_or_rejected": rejections, "rechecks": self.rechecks,
            "stage_elapsed_s": self.stage_times, "ledger": self.ledger.snapshot(),
            "capture_time_provider_ledger": self.captured.get("ledger_summary") if self.replay else None,
        }

    def capture(self):
        ledger = self.ledger.snapshot()
        return {
            "schema_version": SCHEMA_VERSION, "as_of": self.now.isoformat(), "base": self.base.isoformat(),
            "materials": {"groups": [{**group, "sources": []} for group in self.materials.get("groups", [])]},
            "sources": [source.model_dump(mode="json") for source in self.sources.values()],
            "leads": self.leads, "claims": [claim.model_dump(mode="json") for claim in self.claims],
            "probes": self.probes, "collection": self.collection, "rechecks": self.rechecks,
            "drafts": self.drafts, "map_records": self.maps.records,
            "stage_elapsed_s": self.stage_times, "ledger": ledger["entries"], "ledger_summary": ledger["by_stage"],
        }


def recent_coverage(event, sources, base):
    """One vote per publisher and distinct article for an exact recent event mention."""
    hosts, titles, coverage = set(), set(), []
    refs = {r.source_id for group in event.citations.values() for r in group}
    for source in sources.values():
        if not source.published_on or not base - timedelta(days=13) <= source.published_on <= base:
            continue
        if source.id not in refs and event.name not in source.text:
            continue
        host, title = publisher_id(source.url), identity(source.title)
        if source_rank(source.url) < 2 or host in hosts or not title or title in titles:
            continue
        if event.name not in source.text and event_key(event.name) not in identity(source.text) and not any(
                r.source_id == source.id for r in event.citations.get("name", [])):
            continue
        hosts.add(host)
        titles.add(title)
        coverage.append({"publisher": host, "date": source.published_on.isoformat(), "url": source.url})
    return coverage


def url_host(url):
    from urllib.parse import urlsplit
    return urlsplit(url).hostname


def review_signature(event):
    return digest(event.model_dump(mode="json", include={
        "venue", "dates", "schedule", "admission", "citations", "observed_on", "valid_through", "state"}))


def matches_closure(name, body, title):
    key = event_key(name)
    # Preserve full surrounding text: event_key() deliberately collapses
    # aliases and would otherwise also collapse missing notice context.
    aliases = [key, identity(name)]
    if name == BUND:
        aliases.extend(["外滩源圣诞集市", "christkindlmarktonthebund", "外滩源暖冬市集"])
    return any(CLOSURE.search(line) and any(alias in identity(line) for alias in aliases)
               and not re.search(r"如遇|可能|如有变动|may be|subject to|导览", line, re.I)
               for line in [title, *body.splitlines()] if len(line) <= 360)


def known_venue_closure(event, page):
    if getattr(event, "anchor_role", None) == "seasonal_anchor":
        # Respect a single-date closure already accounted for by the calendar.
        # Any additional closure or end-of-season notice still needs review.
        closed_dates = [day for day, hours in event.schedule.overrides.items() if not hours]
        notices = [line for line in [page.title, *page.text.splitlines()]
                   if matches_closure(event.venue.name, line, "")]
        return bool(notices) and all(
            not re.search(r"观赏期已?结束|延期|改期|取消|停办|起暂停|另行通知|(?:至|到)\s*\d", line) and
            any(date_mentions(line, day) and ref.source_id == page.id and
                normalize(line) in normalize(ref.quote) and normalize(ref.quote) in normalize(page.text)
                for day in closed_dates for ref in event.citations.get("hours", []))
            for line in notices)
    return any(ref.source_id == page.id and normalize(ref.quote) in normalize(page.text)
               for ref in event.citations.get("venue_closure", []))


def keep_future_slots(route, now):
    from .events import minutes
    from .routes import clock_label

    local = now.astimezone(SHANGHAI)
    cutoff = local.hour * 60 + local.minute + 1
    day = local.date().isoformat()
    slots = []
    for row in route["experience_slots"]:
        if row["date"] < day or row["date"] == day and minutes(row["start_latest"]) < cutoff:
            continue
        if row["date"] == day and minutes(row["start_earliest"]) < cutoff:
            bump = max(0, cutoff - minutes(row["suggested_start"]))
            row["start_earliest"] = clock_label(cutoff)
            for key in ("suggested_start", "expected_event_arrival", "suggested_finish"):
                row[key] = clock_label(minutes(row[key]) + bump)
        slots.append(row)
    route["experience_slots"] = slots
    if slots:
        route["valid_from"], route["valid_through"] = slots[0]["date"], slots[-1]["date"]
