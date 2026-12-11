"""Local, self-contained review report. Provider and model text is escaped."""

from html import escape
from pathlib import Path
import json

from .events import source_url
from .providers import redact


def h(value):
    return escape(str(value if value is not None else "未知"), quote=True)


def item_list(values):
    return "<ul>" + "".join(f"<li>{h(value)}</li>" for value in values) + "</ul>"


def table(head, rows):
    return ('<div class="table"><table><thead><tr>' + "".join(f"<th>{h(cell)}</th>" for cell in head) +
            "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{h(cell)}</td>" for cell in row) + "</tr>"
                                          for row in rows) + "</tbody></table></div>")


def source_link(row):
    url = source_url(row["url"])
    name = h(row["title"] or row["url"])
    return f'<a href="{h(url)}" rel="noreferrer">{name}</a>' if url else name


CH = {
    "probe": "能力探测", "preflight": "首次能力探测", "collection": "来源检索和抓取",
    "extraction": "结构化提取", "supplement": "人工复核材料",
    "autonomous_discovery": "自主发现", "evidence_gap_search": "证据缺口补查", "seasonal_access_search": "时令入园条件复核",
    "autonomous_research": "发现及补查", "autonomous_routing": "编排与步行核验",
    "drafting": "主题编排", "routing": "地点与步行核验", "recheck": "导出前来源复核",
    "search": "搜索", "fetch": "正文抓取", "model": "模型", "amap": "高德",
    "deepseek_search": "DeepSeek 自动搜索", "deepseek_web_tools": "DeepSeek 联网工具",
    "manual_public": "人工补充的公开来源", "tracemate": "TraceMate 自建库",
    "event_anchor": "活动锚点", "seasonal_anchor": "时令锚点", "setting": "开场", "transition": "过渡", "closing": "收束",
    "festival": "Festival Walks", "seasonal": "Seasonal Walks", "whats_on": "What's On",
    "observation": "近期实况", "observed_date": "实况日期", "access": "公众可达",
    "venue": "场所", "name": "活动名", "dates": "展期 / 活动日期", "hours": "开放安排",
    "admission": "票务与预约", "features": "活动亮点", "venue_closure": "场所临时关闭",
}
REASONS = {
    "name_without_page_evidence": "活动名缺正文依据",
    "dates_without_current_edition_evidence": "缺当届准确日期",
    "no_open_day_in_window": "窗口内无已核验开放日期",
    "event_evidence_pending": "活动证据待补",
    "autonomous_evidence_pending": "自主补查后仍缺证据",
    "venue_identity_or_entrance_unverified": "地点或入口待核验",
    "too_few_candidate_places": "合适的公共体验节点不足",
    "no_verified_route_draft": "路线草案未通过核验",
    "pre_export_recheck_failed": "活动复核未通过",
    "cancellation_or_postponement_evidence": "活动已发现取消或改期通知",
    "conflicting_venue_reopening": "场所重开日期冲突",
    "route_trial_limit": "本轮尚未试走该候选",
    "no_future_start_after_recheck": "复核后无可用出发时段",
}


def route_card(route, events, sources, places):
    seasonal = bool(route.get("seasonal_anchor_id"))
    event = events[route.get("event_id") or route["seasonal_anchor_id"]]
    checks = []
    for field, refs in event["citations"].items():
        for ref in refs:
            source = sources[ref["source_id"]]
            channels = "、".join(CH.get(item, item) for item in source["channels"])
            when = f'发布 {source["published_on"] or "未知"} · 获取 {source["retrieved_at"][:19]} UTC'
            checks.append(f'<li><strong>{h(CH.get(field, field))}</strong> · {source_link(source)}'
                          f'<small>{h(channels)} · {h(when)}</small><blockquote>{h(ref["quote"])}</blockquote></li>')
    stops = []
    for node in route["nodes"]:
        place = places[node["place_id"]]
        label = f'{CH.get(node["role"])} · {CH.get(place["origin"], "高德")} · {place["kind"].title()}'
        entry = f' · 到达点 {place["entrance_name"]}' if place.get("entrance_name") else ""
        stops.append(f'<li><strong>{h(place["name"])}</strong><small>{h(label + entry)}</small>'
                     f'<p>{h(node["experience"])} <span>{h(node["stay_min"])} 分钟</span></p></li>')
    slots = route["experience_slots"]
    schedule = table(("日期", "建议出发", "到达锚点", "预计结束",
                      "日间建议" if event.get("scheduling_basis") == "daylight_public_path" else "开放时段", "最晚入场"),
                     ((row["date"], row["suggested_start"], row["expected_event_arrival"], row["suggested_finish"],
                       row["event_opens"] + "–" + row["event_closes"], row["event_last_entry"]) for row in slots))
    directions = table(("步行段", "米", "分钟"), (
        (f'{places[leg["from_place_id"]]["name"]} → {places[leg["to_place_id"]]["name"]}'
         if leg["kind"] == "connector" else f'{places[leg["to_place_id"]]["name"]} 路段内部',
         round(leg["distance_m"]), leg["minutes"]) for leg in route["legs"]))
    score = table(("项", "分数", "依据"),
                  ((key, value["value"], value["basis"]) for key, value in route["score"]["components"].items()))
    span = (f'实况日期 {h(event["observed_on"])} · {h(event["landscape"])}' if seasonal else
            f'{h(event["dates"]["starts"])} 至 {h(event["dates"]["ends"])}')
    admission = f'<p>{h(event["admission"]["note"])}</p>' if event.get("admission") else ""
    return f"""<article>
        <div class="location">{h(CH.get(route.get("theme"), ""))} · {h(route["district"])} · {h(route["valid_from"])} 至 {h(route["valid_through"])}</div>
        <h2>{h(route["title_zh"])}</h2><p class="english" lang="en">{h(route["title_en"])}</p>
        <p>{h(route["description"])}</p>
        <div class="metrics">{route["walking_distance_m"] / 1000:.2f} km · 步行 {h(route["walking_minutes"])} 分钟
        · 建议停留 {h(route["stay_minutes"])} 分钟 · 总体验约 {h(route["experience_minutes"])} 分钟 · {h(route["score"]["total"])} 分</div>
        <p><strong>{h(event["name"])}</strong> · {span}</p>{admission}
        <ol class="stops">{"".join(stops)}</ol>
        <details><summary>逐日出发建议（上海时间）</summary>{schedule}</details>
        <details><summary>高德实际步行分段</summary>{directions}</details>
        <details><summary>证据来源和评分</summary><ul class="sources">{"".join(checks)}</ul>{score}</details>
        <details><summary>体验限制</summary>{item_list(route["limitations"])}</details></article>"""


STYLE = """
:root{color-scheme:light;--ink:#142822;--green:#14654d;--cream:#f3f6f1;--line:#d5dfd5}
*{box-sizing:border-box}body{margin:0;background:var(--cream);color:var(--ink);
font:16px/1.55 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:68rem;margin:auto;padding:clamp(1rem,4vw,3rem)}
header{border-bottom:3px solid var(--green);padding-bottom:1rem;margin-bottom:1.8rem}
h1,h2,h3,p{margin:0 0 .65rem}h1{font-size:clamp(2rem,6vw,3.65rem);line-height:1.08}
h2{font-size:clamp(1.35rem,3vw,2rem);line-height:1.2}.english,.location,small{color:#365749}
article,section{background:white;border:1px solid var(--line);border-radius:1rem;padding:clamp(1rem,3vw,1.8rem);margin:0 0 1rem}
.location,.metrics{font-size:.9rem;font-weight:650}.metrics{background:#e7f2e9;padding:.65rem .8rem;border-radius:.5rem;margin:1rem 0}
ol.stops{padding-left:1.5rem}.stops li{padding:.25rem 0 .35rem .3rem}.stops li::marker{color:var(--green);font-weight:700}
.stops p{margin:0}.stops span{white-space:nowrap;color:#465e54}small{display:block;margin:.14rem 0}
details{border-top:1px solid var(--line);margin-top:.7rem;padding-top:.6rem}summary{font-weight:650;cursor:pointer}
a{color:#0b6451}blockquote{margin:.2rem 0 .7rem;padding-left:.7rem;border-left:2px solid var(--line)}
.table{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{border-bottom:1px solid var(--line);text-align:left;padding:.45rem}
.pending{padding-left:1.25rem;overflow-wrap:anywhere}.footnote{font-size:.9rem}
"""


def autonomous_details(report):
    blocks = []
    for case in report["case_results"].values():
        outcome = "证据通过" if case["evidence_verified"] else "证据待核验"
        if case["route_requested"]:
            outcome += " · " + ("路线通过" if case["route_verified"] else "路线未通过")
        rounds = []
        for run in case["rounds"]:
            changes = ("、".join(run["gaps_before"]) or "初始查询") + " → " + ("、".join(run["gaps_after"]) or "通过")
            queries = [f'{row["query"]}（{row["hits"]} 个结果）' for row in run["queries"]]
            links = "".join(f'<li>{source_link(report["sources"][sid])}</li>' for sid in run["new_source_ids"])
            rounds.append(f'<p><strong>{h(CH[run["stage"]])}</strong> {h(changes)}</p>{item_list(queries)}<ul>{links}</ul>')
        if case["evidence_verified"]:
            final_sources = "".join(f'<li>{source_link(report["sources"][sid])}</li>' for sid in case["final_source_ids"])
            rounds.append(f'<p><strong>最终采用的证据</strong></p><ul>{final_sources}</ul>')
        blocks.append(f'<details><summary>{h(case["goal"])} · {h(outcome)}</summary>{"".join(rounds)}</details>')
    return "".join(blocks)


def render(report):
    target = report["target"]
    begin, end = report["date_window"]
    coverage = report["coverage"]
    autonomous = report.get("protocol") == "phase_2_5"
    subjects = {row["id"]: row for row in [*report["events"], *report.get("seasonal_anchors", [])]}
    routes = "".join(route_card(route, subjects, report["sources"],
                                report["places"]) for route in report["routes"])
    pending = table(("活动", "状态", "明细"), ((row["event"], REASONS.get(row["reason"], row["reason"]),
                                            json.dumps(row["details"], ensure_ascii=False) if row.get("details") else "")
                                           for row in report["pending_or_rejected"])) if report["pending_or_rejected"] else "<p>暂无。</p>"
    ledger = report["ledger"]["by_stage"]
    stats = table(("阶段", "服务", "请求", "成功 / 空 / 失败", "缓存", "请求用时 (秒)", "用量 (输入 / 输出 token)", "估算费用 USD", "费用未知请求"),
                  ((CH.get(stage, stage), CH[kind], row["requests"],
                    f'{row["successful"]} / {row["empty"]} / {row["failed"]}', row["cache_hits"], row["request_elapsed_s"],
                    f'{row["tokens"].get("input_tokens", 0):,} / {row["tokens"].get("output_tokens", 0):,}',
                    row["estimated_usd"], row["requests_with_unknown_cost"])
                   for stage, block in ledger.items() for kind, row in block.items()))
    timing_labels = {"routing": "路线生成与核验（含来源复核）"}
    timings = table(("阶段", "实际用时 (秒)"), ((timing_labels.get(key, CH.get(key, key)), value)
                                         for key, value in report["stage_elapsed_s"].items()))
    live_mode = "历史证据重放 · 活动开放及路径以当时记录为准" if report["mode"] == "historical_replay" else "本次实验 · 上海时间"
    if report.get("offline_audit"):
        live_mode = "本次实采与离线复核 · 上海时间"
    totals = " · ".join(f'{CH[kind]} {report["ledger"]["counts"].get(kind, 0)}/{limit[-1]}'
                        for kind, limit in report["ledger"]["limits"].items())
    wanted = "2" if autonomous else "3–5"
    result = f'{len(report["routes"])} 条路线 · {wanted} 条目标{"达成" if target["met"] else "未达成"}'
    bund = "外滩源圣诞主题已纳入" if target["bund_included"] else "外滩源圣诞主题未纳入"
    p = report["probes"]
    probes = table(("能力", "可用", "HTTP / 状态"),
                   ((label, p.get(key, {}).get("usable"), p.get(key, {}).get("http_status") or p.get(key, {}).get("error"))
                    for key, label in (("search", "DeepSeek Search"), ("fetch", "DeepSeek Fetch"))))
    queries = report["collection"].get("queries", [])
    query_rows = (table(("方向", "查询", "返回链接", "受信任来源"), (
        (row["topic"], row["query"], row.get("results", row.get("error")), row.get("supported_publishers"))
        for row in queries)) if queries else "<p>暂无自动搜索记录。</p>")
    review_notes = report["collection"].get("review_notes")
    review_rows = (f'<details><summary>人工核对记录</summary>{item_list(review_notes)}</details>' if review_notes else "")
    source_report = (
        f'<p>{len(report["events"])} 个活动、{len(report.get("seasonal_anchors", []))} 个时令锚点通过证据核验。</p>'
        + autonomous_details(report) if autonomous else
        f'<p>关键证据均来自自动发现链接的活动 {h(coverage["phase1_with_automatic_sources"])} 个。'
        f'使用了人工补充链接的活动 {h(coverage["phase1_using_manual_source_evidence"])} 个。</p>'
        f'<details><summary>检索覆盖与返回数量</summary>{query_rows}</details>{review_rows}')
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Shanghai Now · Phase {"2.5" if autonomous else "1–2"}</title><style>{STYLE}</style></head><body><main>
    <header><p>{live_mode}</p><h1>Shanghai Now 此刻上海</h1>
    <p>{h(begin)} 至 {h(end)} · {h(result)} · {h(bund)}</p></header>
    {routes}
    <section><h2>检索与核验</h2>{probes}
    <p>自动搜索返回 {h(report["collection"].get("search_result_urls", 0))} 个不同链接，
    得到 {h(coverage["readable_pages"])} 份可读页面。</p>{source_report}
    <details><summary>待核验与未入选活动</summary>{pending}</details></section>
    <section><h2>调用与费用</h2><p>{h(totals)}</p>{stats}{timings}
    <p class="footnote">费用按 DeepSeek 官方独立接口单价和模型峰值费率估算；实际账单及高德费用未知。</p></section>
    </main></body></html>"""


def write_json(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(redact(data), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def write_report(folder, report):
    folder = Path(folder)
    write_json(folder / "report.json", report)
    (folder / "report.html").write_text(render(redact(report)), encoding="utf-8")
