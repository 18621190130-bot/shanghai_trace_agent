"""Phase 2.5: search public evidence, then spend the remaining budget on routes."""

from datetime import date, datetime, timedelta
import re
import time
from urllib.parse import urlsplit

from pydantic import ValidationError

from .events import BUND, Claims, SHANGHAI, event_key, identity, reconcile, source_rank, utcnow, window_days
from .experiment import EXTRACT, Experiment, keep_future_slots
from .providers import BudgetReached, ProviderError, publication
from .routes import PlacePool, diverse_routes
from .seasonal import SeasonalClaim, SeasonalClaims, resolve_observations


LIMITS = {kind: (cap, cap) for kind, cap in {"search": 15, "fetch": 30, "model": 15, "amap": 60}.items()}
# These are publication entry points, reusable independently of the current edition.
SOURCE_DIRECTORY = {
    "culture": ("https://whlyj.sh.gov.cn/", "https://www.meet-in-shanghai.net/"),
    "landscape": ("https://lhsr.sh.gov.cn/", "https://www.shanghai.gov.cn/"),
    "museum": ("https://wbmshanghai.com/",),
    "visitor_services": ("https://www.smartshanghai.com/", "https://sh.bendibao.com/"),
}
WEST = "计算万千世界"
CASES = {"bund": BUND, "west_bund": WEST, "seasonal": "上海近期时令景观"}
TERM_HINTS = {
    "name": "现届名称 官方", "venue": "举办地址 人行入口 场地",
    "dates": "日期 展期 当届", "hours": "开放时间 周几 休场 最晚入场",
    "admission": "购票 预约 入场", "features": "特色 正文",
    "access": "开放时间 入口 门票 预约", "observation": "近期实况 最新 当前状态",
}
LANDSCAPE_TERMS = {
    1: "腊梅 冬景", 2: "腊梅 梅花", 3: "早樱 玉兰 梅花", 4: "樱花 海棠 杜鹃",
    5: "月季 绣球", 6: "绣球 荷花", 7: "荷花 夏日花景", 8: "荷花 紫薇",
    9: "彼岸花 桂花", 10: "桂花 秋色", 11: "梧桐 银杏 秋叶", 12: "落叶 银杏 梧桐 落羽杉",
}
SEASON_PROMPT = """只调用一次函数，observations 里填写至多两处近期可信的上海时令景观（不是正式活动）。优先当季官方园林、文旅实况。
所有事实都用给定资料的 source_id 和不超过120字的连续正文原文作证。不要从月份、往年、预计或页面抓取日期推断实况。
observed_on 是实际观赏状态的日期；同期实况报道可用同一篇的发布日期，必须是实况。能引用实际观测日期则填 observed_date。
缺失证据的景观可作为候选，需要给精确 venue.name 以便下轮补查。venue 可用 point、area、segment。
venue.name 只填正式地名，地址和植物位置放在独立字段或引文。园区/公园（scheduled）要有人行到达范围、确切开放时刻、周几、闭园例外和入园规则的小时/入场证据，
优先从同一公园的官方游园指南补足。仅明确免预约才用 not_required，否则免费且预约未注明填 check_availability。\n街道甲路（乙路—丙路）用 segment，name=甲路，junction=[]，segment_endpoints=[[甲路,乙路],[甲路,丙路]]。\n街道/人行步道仅当有正文证实是公开可走的开放空间时用 public_path，
不推断24小时营业，不给公园中心冒充入口。街道路段起止交叉路口若没有现成证据，留空待补查。
每个开放规则用 HH:MM 和中文星期（周一至周日），逐日例外填 schedule.overrides，闭园日用空数组。
举证字段 observation 只用具体已实见的变化或花叶状态。venue 写原文的观赏范围，对应 open access；
未核验状态可返回 unconfirmed。published_end 仅在来源明确提及该景观结束日期时填写。"""


def hosts(key):
    return " OR ".join("site:" + urlsplit(link).hostname for link in SOURCE_DIRECTORY[key])


def base_queries(case, base):
    stamp = f"{base.year}年{base.month}月"
    if case == "bund":
        return [f"{stamp} 上海 外滩源暖冬嘉年华 圣诞市集 圆明园路 本届 日期 地点",
                f"{base.year} Christkindlmarkt on the Bund Shanghai dates hours tickets"]
    if case == "west_bund":
        return [f"{WEST} 展期 西岸美术馆 {hosts('museum')}"]
    season = LANDSCAPE_TERMS[base.month]
    return [f"{stamp} 上海 {season} 最新实况 观赏 公园 {hosts('landscape')}",
            f"{stamp} 上海 {season} 近一周 实地 观赏路段 {hosts('culture')}",
            f"{stamp} 上海 最新实拍 {season} 公园 观赏 开放时间"]


def query_for_gap(case, base, reasons, attempt, venue=None):
    fields = []
    keywords = ("observed", "observation", "viewing_area", "access", "hours", "admission", "dates", "venue", "name", "features")
    for reason in reasons:
        for field in keywords:
            if field in reason:
                fields.append({"observed": "observation", "viewing_area": "venue"}.get(field, field))
                break
    fields = list(dict.fromkeys(fields)) or ["dates", "hours", "admission"]
    # A query follows the diagnostic: prefer closures/slot mismatches and
    # unresolved admission over repeating an announcement with its dates.
    if case == "west_bund":
        field_terms = " ".join(TERM_HINTS[field] for field in fields[:3])
        if set(fields) <= {"hours", "admission"}:
            subject = "参观指南" if attempt == 1 else WEST + " 展览票"
        else:
            subject = f"{WEST} {base.year} 展览"
        return f"西岸美术馆 {field_terms} {subject} {hosts('museum')}"
    if case == "bund":
        hints = " ".join(TERM_HINTS[field] for field in fields[:3])
        if attempt == 1:
            return f"{base.year} 外滩源 暖冬嘉年华 圣诞集市 {hints} 官方 票务"
        if "hours" in fields or "admission" in fields:
            return f"{base.year} Christkindlmarkt on the Bund opening hours tickets {hosts('visitor_services')}"
        return f"{base.year}年{base.month}月 外滩源暖冬嘉年华 {hints} {hosts('culture')}"
    if venue:
        stamp = f"{base.year}年{base.month}月" if fields[0] != "access" else ""
        hints = " ".join(TERM_HINTS[field] for field in fields[:3])
        return f"上海 {venue[:40]} {stamp} {hints} 官方游园 {'近期' if attempt > 1 else ''}".strip()
    return f"{base.year}年{base.month}月 上海 {LANDSCAPE_TERMS[base.month]} 本周景观 实地 观赏 游园 {hosts('culture') if attempt > 1 else hosts('landscape')}"


def matches_case(case, name):
    if case == "bund":
        return event_key(name) == identity(BUND)
    return identity(WEST) in identity(name) or "computerworlds" in identity(name)


def current_publication(source):
    """Some official pages expose a dateline in the article rather than metadata."""
    if source.published_on:
        return source
    date_pattern = r"(20\d{2})[-./年]\s*(\d{1,2})[-./月]\s*(\d{1,2})"
    match = re.search(r"(?:发布时间|发布日期|发布于|发稿时间|出版时间)[ :：]*" + date_pattern,
                      source.text[:3000])
    if not match:
        # A standalone date after the article title is distinct from the
        # dynamically rendered site-header date before it.
        lines = source.text.splitlines()
        for index, line in enumerate(lines[:28]):
            if identity(line) == identity(source.title):
                match = next((m for following in lines[index + 1:index + 5]
                              if (m := re.fullmatch(date_pattern + r"(?:日|\s+\d{2}:\d{2})?", following))), None)
                if match:
                    break
    if match:
        try:
            return source.model_copy(update={"published_on": date(*(int(x) for x in match.groups()))})
        except ValueError:
            pass
    return source


class AutonomousExperiment(Experiment):
    def __init__(self, base, *, capture=None, replay=False, checkpoint=None):
        if capture and (capture.get("protocol") != "phase_2_5" or capture.get("materials", {}).get("groups") or
                        any(source["channels"] != ["deepseek_search"] for source in capture.get("sources", []))):
            raise ValueError("Autonomous mode starts empty or continues its own automatic Phase 2.5 checkpoint.")
        if capture and not replay and datetime.fromisoformat(capture["as_of"]).astimezone(SHANGHAI).date() != utcnow().astimezone(SHANGHAI).date():
            raise ValueError("A live checkpoint must be from today in Shanghai.")
        super().__init__(base, capture=capture, replay=replay, checkpoint=checkpoint, limits=LIMITS)
        self.product = not replay and not capture
        self.seasonal_claims = [SeasonalClaim.model_validate(raw) for raw in self.captured.get("seasonal_claims", [])]
        self.cases = self.captured.get("cases", {key: {"rounds": [], "goal": label} for key, label in CASES.items()})
        self.attempted_urls = {row["label"] for row in self.ledger.rows if row["kind"] == "fetch" and row["attempted"]}
        self.search_queries = {row["label"] for row in self.ledger.rows if row["kind"] == "search" and row["attempted"]}
        self.seasonal_recovery_used = self.captured.get("seasonal_recovery_used", False)
        self.seasonal_access_verification_used = self.captured.get("seasonal_access_verification_used", False)

    def structured(self, stage, label, model, payload, instruction, reason=None):
        result = super().structured(stage, label, model, payload, instruction, reason=reason)
        if isinstance(result, dict) and result["reason"] == "invalid_model_output":
            calls = self.model.last_tool_calls or []
            if len(calls) != 1 or calls[0].get("function", {}).get("name") != label:
                result["validation"] = [{"error": "expected_one_tool_call", "received": len(calls)}]
            else:
                try:
                    model.model_validate_json(calls[0]["function"]["arguments"])
                except ValidationError as exc:
                    result["validation"] = [{"field": ".".join(str(x) for x in item["loc"]), "error": item["type"]}
                                            for item in exc.errors(include_input=False)[:8]]
        return result

    def search(self, case, query, stage):
        query = re.sub(r"\s+", " ", query).strip()[:128]
        if query in self.search_queries or self.ledger.counts["search"] >= 13:
            return []
        self.search_queries.add(query)
        try:
            hits = self.web.search(query, stage=stage, count=10)
        except ProviderError as exc:
            return [{"query": query, "error": exc.code, "hits": 0}]
        for hit in hits:
            self.merge_lead(hit, case)
        return [{"query": query, "hits": len(hits), "trusted": sum(bool(source_rank(hit["url"])) for hit in hits)}]

    def retrieve(self, case, stage, allowance, *, reasons=(), venue=None):
        selected = []
        day = self.now.astimezone(SHANGHAI).date()
        rows = (lead for lead in self.leads.values() if case in lead["topics"] and
                lead["url"] not in self.attempted_urls and source_rank(lead["url"]))
        needs_service = any("access" in reason or "hours" in reason or "admission" in reason for reason in reasons)

        def priority(lead):
            title = lead["title"]
            good_service = bool(re.search("参观指南|开放时间|购票|售票|游园|Admission|ticket|hours", title, re.I))
            publication_day = publication(lead["url"], lead.get("published"))
            recent = bool(publication_day and day - timedelta(days=6) <= publication_day <= day)
            if case == "seasonal":
                targeted = venue and identity(venue) in identity(title)
                return (bool(targeted), good_service if needs_service else recent, source_rank(lead["url"]),
                        bool(re.search("实况|观赏|落叶|枫叶|落羽杉|梧桐|银杏", title)))
            event_related = matches_case(case, title)
            direct_info = "/visit" in lead["url"] or "/ticket" in lead["url"] or "/event/" in lead["url"]
            return ((good_service or direct_info) if needs_service else event_related,
                    event_related, source_rank(lead["url"]), recent)

        limit = min(27 if stage == "seasonal_access_search" else 25, self.ledger.counts["fetch"] + allowance)
        for row in sorted(rows, key=priority, reverse=True):
            if self.ledger.counts["fetch"] >= limit:
                break
            self.attempted_urls.add(row["url"])
            try:
                source = self.web.fetch(row, stage=stage)
            except BudgetReached:
                break
            if source:
                source = current_publication(source)
                self.sources[source.id] = source
                selected.append(source.id)
        return selected

    def extract(self, case, stage, new_sources, reasons):
        if not new_sources or self.ledger.counts["model"] >= (14 if stage == "seasonal_access_search" else 12):
            return None
        sources = [source for source in self.sources.values() if case in self.leads[source.url]["topics"]]
        # Recent gap results get space in the prompt alongside the original
        # announcement. All evidence IDs point to fetched page text.
        sources.sort(key=lambda source: source.id in new_sources, reverse=True)
        packet = {"date": self.base.isoformat(), "today_shanghai": self.now.astimezone(SHANGHAI).date().isoformat(),
                  "case": CASES[case], "evidence_gaps": reasons, "gap_venue": self.cases[case].get("gap_venue"),
                  "sources": [{"id": s.id, "source_id": s.id, "title": s.title, "url": s.url,
                               "published_on": s.published_on.isoformat() if s.published_on else None,
                               "page_text": s.text[:8500]} for s in sources[:8]]}
        if case == "seasonal":
            focus = ("\n如有 gap_venue，仅整理该地点，将近期实况及后续补到的开放、入场证据合成一条。"
                     if stage == "seasonal_access_search" else "")
            result = self.structured(stage, "record_seasonal_observations", SeasonalClaims, packet, SEASON_PROMPT + focus)
            if isinstance(result, SeasonalClaims):
                self.seasonal_claims.extend(result.observations)
                return None
        else:
            instruction = (EXTRACT + f"\n此批只处理「{CASES[case]}」，输出至多两组有正文证据的字段。"
                           "若出现新的权威来源，可据此补齐此前缺口。每项引用必须逐字存在于某页文本，日期仅用有依据的日历日期。"
                           "正文中同一天的两种开放写法必须核对上下文，不把营业场馆的导览预约误当入场预约。")
            result = self.structured(stage, "record_events", Claims, packet, instruction)
            if isinstance(result, Claims):
                self.claims.extend(claim for claim in result.events if matches_case(case, claim.name))
                return None
        return result

    def outcomes(self, case):
        if case == "seasonal":
            anchors, rejected = resolve_observations(self.seasonal_claims, self.sources, self.base, self.now)
        else:
            claims = [claim for claim in self.claims if matches_case(case, claim.name)]
            anchors, rejected = reconcile(claims, self.sources, self.base, self.now)
        if anchors:
            return anchors, []
        if case == "seasonal":
            rejected = [item for item in rejected if not {"no_open_day_in_observation_window",
                        "viewing_area_closed_or_season_ended"}.intersection(item["details"])]
            pending = min(rejected, key=lambda item: (
                not item["venue"], len(item["details"])),
                          default=None)
            if pending:
                self.cases[case]["gap_venue"] = pending["venue"]
                return [], pending["details"]
            return [], ["missing_current_landscape_observation", "missing_viewing_area_evidence"]
        gaps = [gap for item in rejected for gap in item.get("details", [item["reason"]])]
        return [], list(dict.fromkeys(gaps)) or ["missing_name_evidence", "missing_dates_evidence",
                                                "missing_hours_evidence", "missing_admission_evidence"]

    def research(self):
        if self.stage_times.get("autonomous_research"):
            self.recover_seasonal_extraction()
            self.verify_seasonal_access()
            return
        started = time.monotonic()
        for index in range(3):
            for case, info in self.cases.items():
                before, reasons = self.outcomes(case)
                if (index and before) or any("cancellation_or_postponement" in stage for stage in reasons):
                    continue
                stage = "autonomous_discovery" if index == 0 else "evidence_gap_search"
                venue = info.get("gap_venue") if case == "seasonal" else None
                queries = (base_queries(case, self.base) if index == 0 else
                           [query_for_gap(case, self.base, reasons, index, venue)])
                searches = [entry for query in queries for entry in self.search(case, query, stage)]
                allowance = {"bund": 4, "west_bund": 2, "seasonal": 5}[case] if index == 0 else 2
                incoming = self.retrieve(case, stage, allowance, reasons=reasons if index else (), venue=venue)
                failure = self.extract(case, stage, incoming, reasons if index else [])
                self.now = utcnow()
                after, pending = self.outcomes(case)
                info["rounds"].append({"stage": stage, "gaps_before": reasons if index else [],
                                       "queries": searches, "new_source_ids": incoming, "extraction_issue": failure,
                                       "gaps_after": pending, "verified_after": [anchor.name for anchor in after]})
                self.save_progress()
        self.recover_seasonal_extraction()
        self.verify_seasonal_access()
        self.probes = {kind: {"usable": any(row["kind"] == kind and row["status"] == "ok" and
                                           row["provider"] == "deepseek_standalone" for row in self.ledger.rows)}
                       for kind in ("search", "fetch")}
        self.stage_times["autonomous_research"] = round(time.monotonic() - started, 3)
        self.save_progress()

    def recover_seasonal_extraction(self):
        """A single recovery pass using the same autonomous evidence and quota."""
        if self.seasonal_recovery_used or self.replay or "seasonal" not in self.cases or self.outcomes("seasonal")[0]:
            return
        rounds = self.cases["seasonal"]["rounds"]
        if not any((row.get("extraction_issue") or {}).get("reason") == "invalid_model_output" for row in rounds):
            return
        self.seasonal_recovery_used = True
        stage = "evidence_gap_search"
        seeds = [s.id for s in self.sources.values() if "seasonal" in s.topics and s.published_on and
                 self.now.astimezone(SHANGHAI).date() - timedelta(days=6) <= s.published_on <= self.now.astimezone(SHANGHAI).date()]
        if not seeds:
            return
        _, gaps = self.outcomes("seasonal")
        failure = self.extract("seasonal", stage, seeds, gaps)
        found, pending = self.outcomes("seasonal")
        rounds.append({"stage": stage, "gaps_before": gaps, "queries": [], "new_source_ids": [],
                       "reused_source_ids": seeds, "extraction_issue": failure, "gaps_after": pending,
                       "verified_after": [anchor.name for anchor in found]})
        self.save_progress()

    def verify_seasonal_access(self):
        """One focused access lookup after a recent observation has been located."""
        if self.seasonal_access_verification_used or not self.seasonal_claims:
            return
        anchors, gaps = self.outcomes("seasonal")
        venue = self.cases["seasonal"].get("gap_venue")
        access_gaps = {"missing_admission_evidence", "missing_or_conflicting_access_hours"}
        if anchors or not venue or not access_gaps.intersection(gaps) or set(gaps) - access_gaps:
            return
        self.seasonal_access_verification_used = True
        stage = "seasonal_access_search"
        query = query_for_gap("seasonal", self.base, sorted(gaps), 2, venue)
        searches = self.search("seasonal", query, stage)
        new = self.retrieve("seasonal", stage, 2, reasons=gaps, venue=venue)
        failure = self.extract("seasonal", stage, new, gaps)
        found, after = self.outcomes("seasonal")
        self.cases["seasonal"]["rounds"].append({
            "stage": stage, "gaps_before": gaps, "queries": searches, "new_source_ids": new,
            "extraction_issue": failure, "gaps_after": after, "verified_after": [anchor.name for anchor in found]})
        self.save_progress()

    def generate(self):
        started = time.monotonic()
        if not self.replay:
            self.now = utcnow()
        pool = PlacePool(self.maps)
        grouped = {case: self.outcomes(case) for case in CASES}
        events = [anchor for case in ("bund", "west_bund") for anchor in grouped[case][0]]
        seasonal = grouped["seasonal"][0]
        rejected = [{"event": CASES[case], "reason": "autonomous_evidence_pending", "details": gaps}
                    for case, (_, gaps) in grouped.items() if gaps]
        verified_routes = []
        for case in ("bund", "seasonal"):
            for subject in grouped[case][0][:2]:
                try:
                    anchor_id = pool.anchor(subject)
                    if not anchor_id:
                        rejected.append({"event": subject.name, "reason": "venue_identity_or_entrance_unverified"})
                        continue
                    subject.place_id = anchor_id
                    candidates = pool.nearby(subject, anchor_id, autonomous=True)
                    if len(candidates) < 2:
                        rejected.append({"event": subject.name, "reason": "too_few_candidate_places"})
                        continue
                    rounds_limit = 0 if self.drafts.get(subject.id) else (2 if case == "seasonal" else 1)
                    routes, failures = self.propose(subject, pool, candidates, {}, rounds_limit=rounds_limit)
                    if not routes:
                        rejected.append({"event": subject.name, "reason": "no_verified_route_draft", "details": failures})
                        continue
                    check = self.review(subject)
                    if check["status"] != "confirmed" or check["notice_search"] != "searched":
                        rejected.append({"event": subject.name, "reason": "pre_export_recheck_failed",
                                         "details": check.get("changes") or [check["status"], check.get("notice_search")]})
                        continue
                    for route in routes:
                        keep_future_slots(route, datetime.fromisoformat(check["checked_at"]))
                    usable = [route for route in routes if route["experience_slots"]]
                    verified_routes.extend(diverse_routes(usable, 1))
                    if usable:
                        break
                except (ProviderError, ValueError) as exc:
                    rejected.append({"event": subject.name, "reason": getattr(exc, "code", "provider_or_evidence_invalid")})
                finally:
                    self.save_progress()
        self.stage_times["autonomous_routing"] = round(time.monotonic() - started, 3)
        chosen = diverse_routes(verified_routes, 2)
        report = self.report(events, rejected, chosen, pool.places, "complete")
        report["protocol"] = "phase_2_5"
        report["case_results"] = {case: {**self.cases[case], "evidence_verified": bool(anchors), "unresolved_gaps": gaps,
                                         "verified_subjects": [anchor.name for anchor in anchors],
                                         "final_source_ids": sorted({ref.source_id for anchor in anchors
                                                                     for rows in anchor.citations.values() for ref in rows}),
                                         "route_requested": case != "west_bund",
                                         "route_verified": any((route.get("seasonal_anchor_id") or route.get("event_id")) == anchor.id
                                                               for route in chosen for anchor in anchors)}
                                  for case, (anchors, gaps) in grouped.items()}
        report["seasonal_anchors"] = [anchor.model_dump(mode="json") for anchor in seasonal]
        report["target"].update(routes=[2, 2], met=len(chosen) == 2,
                                seasonal_included=any(route["theme"] == "seasonal" for route in chosen))
        report["source_directory"] = SOURCE_DIRECTORY
        report["collection"]["search_result_urls"] = sum("deepseek_search" in lead["channels"] for lead in self.leads.values())
        return report

    def capture(self):
        return {**super().capture(), "protocol": "phase_2_5", "cases": self.cases,
                "seasonal_claims": [claim.model_dump(mode="json") for claim in self.seasonal_claims],
                "seasonal_recovery_used": self.seasonal_recovery_used,
                "seasonal_access_verification_used": self.seasonal_access_verification_used}
