"""Evidence, event editions and Shanghai-local opening windows."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


try:
    SHANGHAI = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:  # Windows installs without an IANA database
    SHANGHAI = timezone(timedelta(hours=8), "Asia/Shanghai")
CATEGORY = Literal["festival", "market", "exhibition", "pop_up", "seasonal"]
FACT = Literal["name", "venue", "dates", "hours", "admission", "features", "status", "venue_closure"]
SHORT = Annotated[str, Field(min_length=1, max_length=160)]
CLOSURE = re.compile(r"取消举办|活动取消|停办|临时闭馆|临时闭园|暂停开放|因故延期|活动延期|改期|"
                     r"观赏期已?结束|cancelled|canceled|postponed", re.I)

# Trust applies to the publisher and the cited claim. For example, a generic
# venue-hours article still cannot establish the dates of an exhibit.
PUBLISHERS = {
    4: ("wbmshanghai.com", "museumofartpd.org.cn", "snhm.org.cn", "sstm.org.cn",
        "powerstationofart.com", "rockbundartmuseum.org", "shanghaimuseum.cn",
        "shanghailibrary.cn", "shlibrary.org", "artsbird.com", "swfc-shanghai.com"),
    3: ("shanghai.gov.cn", "sh.gov.cn", "shqp.gov.cn", "pudong.gov.cn", "shpt.gov.cn",
        "shyp.gov.cn", "shhk.gov.cn", "jingan.gov.cn", "songjiang.gov.cn", "meet-in-shanghai.net"),
    2: ("thepaper.cn", "jfdaily.com", "xinmin.cn", "shine.cn", "eastday.com",
        "smartshanghai.com", "bendibao.com", "sina.com.cn", "sina.cn", "people.com.cn",
        "wenhui.whb.cn", "news.cn", "shxwcb.com", "idai.ly", "ifeng.com", "247tickets.com"),
}
VENUE_OFFICIAL_HOSTS = {
    "西岸美术馆": "wbmshanghai.com",
    "浦东美术馆": "museumofartpd.org.cn",
    "上海自然博物馆": "snhm.org.cn",
    "上海博物馆": "shanghaimuseum.cn",
}
BLOCKED = ("xiaohongshu.com", "douyin.com", "xhslink.com", "iesdouyin.com")
BUND = "外滩源暖冬嘉年华"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def utcnow():
    return datetime.now(timezone.utc)


def window_days(base):
    return [base + timedelta(days=offset) for offset in range(14)]


def under(host, root):
    return host == root or host.endswith("." + root)


def source_url(value):
    """Canonical public web URL. Drop tracking parameters and fragments."""
    from urllib.parse import parse_qsl, urlencode

    try:
        value = urlsplit(value)
        host = value.hostname or ""
        if (value.scheme not in ("https", "http") or not host or value.username or
                value.password or value.port or not re.fullmatch(r"[a-z0-9.-]+", host) or
                not re.search(r"\.[a-z]{2,}$", host) or any(under(host, x) for x in BLOCKED)):
            return None
        query = urlencode([(key, val) for key, val in parse_qsl(value.query)
                           if key.casefold() in {"id", "eid", "articleid", "newsid", "code", "groupid"}])
        return urlunsplit((value.scheme, host, value.path or "/", query, ""))
    except (TypeError, ValueError):
        return None


def publisher_id(url):
    host = urlsplit(url).hostname or ""
    for roots in PUBLISHERS.values():
        for root in roots:
            if under(host, root):
                return "sina.com.cn" if root == "sina.cn" else root
    return host.removeprefix("www.")


def source_rank(url):
    host = urlsplit(url).hostname or ""
    return next((rank for rank, roots in PUBLISHERS.items() if any(under(host, x) for x in roots)), 0)


def normalize(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def identity(text):
    return re.sub(r"[^\w]", "", normalize(text).casefold()).replace("_", "")


def event_key(name):
    key = identity(name)
    if (("外滩源" in key and any(word in key for word in ("圣诞", "暖冬嘉年华", "暖冬市集"))) or
            "christkindlmarktonthebund" in key or "germanchristmasmarketonthebund" in key):
        return identity(BUND)
    if "土生土长" in key and ("土壤" in key or key == "土生土长"):
        return "土生土长"
    if "放鹤谷" in key and "菊" in key:
        return "放鹤谷菊花展"
    if "旋外之音" in key and ("音乐谷" in key or "冬日街市" in key):
        return "音乐谷旋外之音冬日街市"
    return re.sub(r"^(?:20\d\d年?)?(?:上海)?", "", key)


class Source(Strict):
    url: str
    title: str
    text: str = Field(min_length=1, max_length=24_000)
    published_on: date | None = None
    retrieved_at: datetime
    channels: list[Literal["deepseek_search", "deepseek_web_tools", "manual_public"]] = Field(min_length=1)
    reading: Literal["deepseek_fetch", "deepseek_web_tools", "public_http", "manual_excerpt"]
    topics: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_source(self):
        if source_url(self.url) != self.url or self.retrieved_at.utcoffset() is None:
            raise ValueError("invalid_source_url_or_timestamp")
        return self

    @property
    def id(self):
        return sha256(self.url.encode()).hexdigest()[:16]


class Citation(Strict):
    source_id: str
    quote: str = Field(min_length=2, max_length=260)


class Venue(Strict):
    name: SHORT
    district: SHORT
    address: SHORT | None = None
    kind: Literal["point", "area", "segment"] = "point"
    entrance: SHORT | None = None
    junction: list[SHORT] = Field(default_factory=list, max_length=2)
    segment_endpoints: list[tuple[SHORT, SHORT]] = Field(default_factory=list, max_length=2)
    closed_through: date | None = None

    @field_validator("district")
    @classmethod
    def district_name(cls, value):
        return value.removeprefix("上海市")

    @model_validator(mode="after")
    def valid_shape(self):
        if len(self.junction) not in (0, 2) or (self.junction and self.kind != "area"):
            raise ValueError("junction_requires_area_and_two_streets")
        if self.kind == "segment" and len(self.segment_endpoints) != 2:
            raise ValueError("segment_requires_two_named_junctions")
        return self


class Dates(Strict):
    starts: date
    ends: date

    @model_validator(mode="after")
    def ascending(self):
        if self.starts > self.ends:
            raise ValueError("event_dates_reversed")
        return self


def minutes(value):
    hour, minute = map(int, value.split(":"))
    return 60 * hour + minute


CLOCK = Annotated[str, Field(pattern=r"^(?:(?:[01]\d|2[0-3]):[0-5]\d|24:00)$")]
WEEK = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
WEEKDAY = Literal["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


class Hours(Strict):
    opens: CLOCK
    closes: CLOCK
    last_entry: CLOCK | None = None

    @model_validator(mode="after")
    def ascending(self):
        start, end = minutes(self.opens), minutes(self.closes)
        if start >= end or self.last_entry and not start <= minutes(self.last_entry) <= end:
            raise ValueError("invalid_same_day_opening_window")
        return self


class Weekly(Hours):
    weekdays: list[WEEKDAY] = Field(min_length=1, max_length=7)

    @field_validator("weekdays", mode="before")
    @classmethod
    def numeric_capture_compatibility(cls, days):
        if isinstance(days, list):
            return [WEEK[day] if type(day) is int and 0 <= day < 7 else day for day in days]
        return days


class Schedule(Strict):
    weekly: list[Weekly] = Field(default_factory=list, max_length=8)
    # An empty list is an explicitly closed date. Dated hours replace weekly rules.
    overrides: dict[date, list[Hours]] = Field(default_factory=dict, max_length=30)

    def for_day(self, day):
        return self.overrides.get(day, [rule for rule in self.weekly if WEEK[day.weekday()] in rule.weekdays])


class Admission(Strict):
    mode: Literal["free", "paid_ticket", "free_reservation", "venue_ticket"]
    note: SHORT
    reservation: Literal["required", "not_required", "check_availability"] = "check_availability"


class Claim(Strict):
    name: SHORT
    category: CATEGORY
    name_en: SHORT | None = None
    # A distinct separately booked session, with its own timestamp in date evidence.
    session_start: datetime | None = None
    venue: Venue | None = None
    dates: Dates | None = None
    schedule: Schedule | None = None
    admission: Admission | None = None
    features: list[SHORT] = Field(default_factory=list, max_length=5)
    status: Literal["scheduled", "cancelled", "postponed"] = "scheduled"
    citations: dict[FACT, list[Citation]]


class Claims(Strict):
    events: list[Claim] = Field(max_length=7)


def clock_mentions(text):
    text = normalize(text)
    result = set()
    pattern = r"(?:(上午|中午|下午|晚上|凌晨)\s*)?(?<!\d)([0-2]?\d)(?::([0-5]\d)|[点时](?:([0-5]?\d)分?)?)(?:\s*([ap]\.?m\.?))?"
    for meridian, hour, colon, han, english in re.findall(pattern, text, re.I):
        hour = int(hour)
        minute = int(colon or han or 0)
        if (meridian in ("下午", "晚上", "中午") or english.lower().startswith("p")) and hour < 12:
            hour += 12
        if english.lower().startswith("a") and hour == 12:
            hour = 0
        if hour < 24 or hour == 24 and minute == 0:
            result.add(hour * 60 + minute)
    for opens, closes, suffix in re.findall(r"\b(\d{1,2})\s*[-–]\s*(\d{1,2})\s*([ap])\.?m\.?", text, re.I):
        if 1 <= int(opens) <= 12 and 1 <= int(closes) <= 12:
            result.update(((int(opens) % 12 + (12 if suffix.lower() == "p" else 0)) * 60,
                           (int(closes) % 12 + (12 if suffix.lower() == "p" else 0)) * 60))
    return result


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def date_mentions(text, day, *, edition=None):
    text = normalize(text)
    month, number = day.month, day.day
    en = MONTHS[month - 1] + r"[a-z]*\.?"
    patterns = [
        rf"(?<!\d)(?:(20\d{{2}})\s*(?:年|[-./])\s*)?0?{month}\s*(?:月|[-./])\s*0?{number}(?!\d)",
        rf"\b{en}\s+0?{number}(?:st|nd|rd|th)?(?!\d)(?:[,]?\s+(20\d{{2}}))?",
        rf"(?<!\d)0?{number}(?:st|nd|rd|th)?\s+{en}(?:[,]?\s+(20\d{{2}}))?\b",
    ]
    return any((int(year) == day.year if year else edition in (None, day.year))
               for pattern in patterns for year in re.findall(pattern, text, re.I))


ONGOING = re.compile(r"(?:展期|展览时间|活动时间)\s*[:：]?\s*即日起\s*(?:至|到|[-~—–])\s*(20\d{2})年(\d{1,2})月(\d{1,2})日")


def ongoing_window(claim, sources, now):
    """A dated official statement proves an interval, not the opening day."""
    if claim.session_start or claim.category != "exhibition":
        return claim
    for ref in claim.citations.get("dates", []):
        src = sources.get(ref.source_id)
        match = ONGOING.search(normalize(ref.quote))
        if (not src or not match or not src.published_on or source_rank(src.url) < 3
                or src.retrieved_at > now + timedelta(minutes=5)
                or src.published_on > now.astimezone(SHANGHAI).date() or not relevant_source(claim, src, "dates")):
            continue
        # Validate a byline date near the title independently of the search timestamp.
        header = re.search(r"(?m)^\s*(20\d{2})-(\d{2})-(\d{2})\s*$", src.text[:400])
        if not header or normalize(ref.quote) not in normalize(src.text):
            continue
        try:
            since = date(*map(int, header.groups()))
            until = date(*map(int, match.groups()))
        except ValueError:
            continue
        if (abs((since - src.published_on).days) > 1 or since > now.astimezone(SHANGHAI).date()
                or since > until or claim.dates and claim.dates.ends != until):
            continue
        preceding = normalize(src.text).split(normalize(ref.quote), 1)[0][-1300:]
        section = re.split(r"(?:展期|展览时间|活动时间)\s*[:：]", preceding)[-1]
        if identity(claim.name) not in identity(section):
            continue
        return claim.model_copy(update={"dates": Dates(starts=since, ends=until)})
    return claim


def supports_dates(claim, refs):
    evidence = " ".join(ref.quote for _, ref in refs)
    years = {int(year) for year in re.findall(r"(?<!\d)(20\d{2})(?!\d)", evidence)}
    for day in (claim.dates.starts, claim.dates.ends):
        for source, ref in refs:
            label = next(iter(years)) if len(years) == 1 else None
            # For an abbreviated start such as "12月10日-2027年2月28日",
            # the issue year is the publication year. An explicit year wins.
            if source.published_on and day == claim.dates.starts and claim.dates.starts.year != claim.dates.ends.year:
                label = source.published_on.year
            edition = label or (source.published_on.year if source.published_on else -1)
            if date_mentions(ref.quote, day, edition=edition):
                break
        else:
            return False
    if not claim.session_start:
        return True
    local = claim.session_start
    return (local.utcoffset() == SHANGHAI.utcoffset(None) and
            claim.dates.starts <= local.date() <= claim.dates.ends and
            any(date_mentions(ref.quote, local.date()) and local.hour * 60 + local.minute in clock_mentions(ref.quote)
                for _, ref in refs))


DAYS = ("一", "二", "三", "四", "五", "六", "日")
EN_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def weekday_mentions(text):
    text = normalize(text).casefold()
    except_days = re.split(r"\bexcept\b|除(?=(?:周|星期))", text, maxsplit=1)
    if len(except_days) == 2:
        return weekday_mentions(except_days[0]) - weekday_mentions(except_days[1].split("，")[0])
    result = set(range(7)) if re.search(r"每天|每日|daily|every day", text) else set()
    if re.search(r"周末|weekends?", text):
        result.update({5, 6})
    if re.search(r"工作日|weekdays?", text):
        result.update(range(5))
    tokens = {**{part: idx for idx, part in enumerate(DAYS)}, "天": 6}
    regex = r"(?:周|星期|礼拜)([一二三四五六日天])(?:\s*(?:至|到|[-–~])\s*(?:周|星期|礼拜)?([一二三四五六日天]))?"
    for begin, end in re.findall(regex, text):
        first, last = tokens[begin], tokens[end or begin]
        result.update(range(first, last + 1) if first <= last else [*range(first, 7), *range(last + 1)])
    for first, end in re.findall(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*(?:\s*(?:to|through|[-–])\s*(mon|tue|wed|thu|fri|sat|sun)[a-z]*)?", text):
        a, b = EN_DAYS.index(first), EN_DAYS.index(end or first)
        result.update(range(a, b + 1) if a <= b else [*range(a, 7), *range(b + 1)])
    return result


def supports_hours(claim, refs, *, allow_regular_daily=False):
    quotes = [ref.quote for _, ref in refs]
    rules = claim.schedule

    def has_times(rule, text):
        clocks = clock_mentions(text)
        return {minutes(rule.opens), minutes(rule.closes)} <= clocks

    all_quotes = " ".join(quotes)
    closed_days = set()
    windows = []
    for source, ref in refs:
        quote = ref.quote
        # Published schedules often wrap between the weekday label and the clocks.
        quote = re.sub(r"(?:(?<=[:：日天五六四三二一])|(?<=Opening Hours)|(?<=Opening hours))\s*\n\s*(?=\d{1,2}[:：])", " ", quote)
        for part in re.split(r"[;；。\n（）(),，]", quote):
            if re.search(r"休市|休息|闭馆|休馆|闭园|不开|closed", part, re.I):
                closed_days.update(weekday_mentions(part))
            elif len(clock_mentions(part)) >= 2:
                windows.append((part, source_rank(source.url)))
    if not rules.weekly and not rules.overrides:
        return False
    if getattr(claim, "category", None) == "exhibition":
        # Only named first-party visitor guides qualify as regular gallery hours.
        allow_regular_daily = allow_regular_daily or bool(refs) and all(
            source_rank(src.url) == 4 and claim.venue and
            (identity(claim.venue.name) in identity(src.title + src.text) or
             (VENUE_OFFICIAL_HOSTS.get(claim.venue.name) and
              under(urlsplit(src.url).hostname or "", VENUE_OFFICIAL_HOSTS[claim.venue.name])))
            for src, _ in refs)
    ordinary = [(part, rank) for part, rank in windows if allow_regular_daily and rank >= 3 and
                re.search(r"(?:开放|开园)时间\s*[:：]|opening hours\s*[:：]?\s*\d", part, re.I) and not weekday_mentions(part)]
    # Several sources can quote the same regular hours. Two incompatible
    # first-party clocks are a conflict, not an invitation to pick one.
    if len({frozenset(clock_mentions(part)) for part, _ in ordinary}) > 1:
        return False
    for rule in rules.weekly:
        days = {WEEK.index(day) for day in rule.weekdays}
        if days & closed_days:
            return False
        def documented_days(part, rank):
            named = weekday_mentions(part)
            # An official general opening window followed by a specific
            # weekly closure documents the remaining regular days. A public
            # park's unqualified hours in first-party guidance are regular
            # hours, subject to any explicit closure or exception.
            generic = (part, rank) in ordinary or closed_days and len(windows) == 1
            return (named or (set(range(7)) if generic else set())) - closed_days
        if not any(has_times(rule, part) and days == documented_days(part, rank) for part, rank in windows):
            return False
        if rule.last_entry and minutes(rule.last_entry) not in clock_mentions(all_quotes):
            advance = re.search(r"提前\s*(1小时|一小时|半小时|\d+分钟)\s*(?:停止|截止)", all_quotes)
            advance_minutes = {"1小时": 60, "一小时": 60, "半小时": 30}
            if not advance:
                return False
            offset = advance_minutes.get(advance[1]) or int(advance[1].removesuffix("分钟"))
            if minutes(rule.closes) - offset != minutes(rule.last_entry):
                return False
    for day, hours in rules.overrides.items():
        specific = [quote for quote in quotes if date_mentions(quote, day)]
        if not specific or (not hours and not re.search(r"闭|休|暂停|不开放|不营业|closed|cancel", " ".join(specific), re.I)):
            return False
        if any(not any(has_times(rule, text) for text in specific) or
               rule.last_entry and minutes(rule.last_entry) not in clock_mentions(" ".join(specific))
               for rule in hours):
            return False
    return True


def validated_facts(claim, sources, now, *, ongoing=False):
    """Keep only fields supported by real, attributed page text."""
    found = {}
    for field, citations in claim.citations.items():
        refs = []
        for ref in citations:
            source = sources.get(ref.source_id)
            if (source and source_rank(source.url) and
                    source.retrieved_at <= now + timedelta(minutes=5) and
                    (not source.published_on or source.published_on <= now.astimezone(SHANGHAI).date())
                    and normalize(ref.quote) in normalize(source.text) and relevant_source(claim, source, field)):
                refs.append((source, ref))
        if refs:
            found[field] = refs
    joined = lambda role: " ".join(ref.quote for _, ref in found.get(role, []))
    checks = {
        "name": event_key(claim.name) in event_key(joined("name")) or identity(claim.name) in identity(joined("name")),
        "venue": claim.venue and identity(claim.venue.name) in identity(joined("venue")) and
                 all(identity(part) in identity(joined("venue"))
                     for part in [*claim.venue.junction, *(road for pair in claim.venue.segment_endpoints for road in pair),
                                  *([claim.venue.entrance] if claim.venue.entrance else [])]) and
                 (not claim.venue.junction or supports_junction(claim.venue.junction, found.get("venue", []))),
        "dates": claim.dates and (ongoing or supports_dates(claim, found.get("dates", []))),
        "hours": claim.schedule and supports_hours(claim, found.get("hours", [])),
        "admission": claim.admission and supports_admission(claim.admission, joined("admission")),
        "features": bool(claim.features),
        "status": claim.status != "scheduled" and CLOSURE.search(joined("status")),
        "venue_closure": claim.venue and claim.venue.closed_through and
                         any(supports_venue_closure(claim.venue, source, ref.quote)
                             for source, ref in found.get("venue_closure", [])),
    }
    return {field: refs for field, refs in found.items() if checks[field]}


def relevant_source(claim, source, field):
    """Tie facts to the event, or explicitly permitted official venue guidance."""
    page = source.title + " " + source.text
    key = event_key(claim.name)
    if key and (key in identity(page) or identity(claim.name) in identity(page) or event_key(page) == key):
        return True
    if (field not in ("hours", "venue", "admission", "venue_closure") or
            claim.category != "exhibition" or not claim.venue or source_rank(source.url) != 4):
        return False
    owner = VENUE_OFFICIAL_HOSTS.get(claim.venue.name)
    return identity(claim.venue.name) in identity(page) or bool(owner and under(urlsplit(source.url).hostname or "", owner))


def supports_junction(junction, refs):
    return any(all(identity(street) in identity(ref.quote) for street in junction) and
               re.search(r"交叉口|路口|corner of|intersection|路\d+号", normalize(ref.quote), re.I)
               for _, ref in refs)


def supports_venue_closure(venue, source, quote):
    if source_rank(source.url) < 3 or identity(venue.name) not in identity(quote) or not CLOSURE.search(quote):
        return False
    # The cited day must be the end of the notice period, not its start
    # or another date mentioned anywhere in the same page.
    return any(date_mentions(tail, venue.closed_through,
                             edition=source.published_on.year if source.published_on else -1)
               for tail in re.findall(r"(?:至|到|\bthrough\b|\buntil\b)\s*([^，。；,;]+)", quote, re.I))


def supports_admission(admission, text):
    free = r"免費|免费|免票|不收门票|free|开放给公众"
    ticket = r"门票|购票|售票|票价|凭票|ticket|\bRMB\b|入场费|票务|通票"
    book = r"预约|reservation|booking|register"
    if not re.search({"free": free, "paid_ticket": ticket,
                      "venue_ticket": ticket, "free_reservation": book}[admission.mode], text, re.I):
        return False
    if admission.reservation == "not_required":
        return bool(re.search(r"(?:无需|无须|免|不用)(?:提前)?预约|no (?:advance )?reservation|walk.ins? (?:welcome|accepted)", text, re.I))
    if admission.reservation == "required":
        return bool(re.search(book, text, re.I) and not re.search(r"无需预约|无须预约|免预约|不用预约", text))
    return True


def _canonical_fact(field, value, days=None):
    if field == "venue":
        return tuple(sorted(identity(road) for road in value.junction)) if value.junction else identity(value.name)
    if field == "admission":
        return value.mode, value.reservation
    if field == "hours":
        return tuple(tuple(sorted((x.opens, x.closes) for x in value.for_day(day))) for day in days)
    return str(value)


class Event(Strict):
    id: str
    name: str
    name_en: str | None
    category: CATEGORY
    district: str
    dates: Dates
    venue: Venue
    schedule: Schedule
    admission: Admission
    features: list[str]
    citations: dict[FACT, list[Citation]]
    session_start: datetime | None = None
    place_id: str | None = None

    @property
    def ongoing(self):
        return any(ONGOING.search(normalize(ref.quote)) for ref in self.citations.get("dates", []))


def reconcile(claims, sources, base, now):
    """Join independent field evidence. Equal-authority disagreements stay pending."""
    groups = defaultdict(list)
    rejections = []
    for claim in claims:
        # A list of surrounding streets does not identify an intersection.
        # Keep the quoted named Area and require a real entrance from the map provider.
        if claim.venue and claim.venue.kind == "area" and claim.venue.junction and any(
                claim.venue.name in ref.quote and "周边" in ref.quote and
                all(street in ref.quote for street in claim.venue.junction) and "、" in ref.quote
                and not re.search("交叉口|路口", ref.quote) and ref.source_id in sources
                and normalize(ref.quote) in normalize(sources[ref.source_id].text)
                for ref in claim.citations.get("venue", [])):
            claim = claim.model_copy(update={"venue": claim.venue.model_copy(update={"junction": []})})
        normalized = ongoing_window(claim, sources, now)
        facts = validated_facts(normalized, sources, now, ongoing=normalized is not claim)
        claim = normalized
        if "name" not in facts:
            rejections.append({"event": claim.name, "reason": "name_without_page_evidence"})
            continue
        key = event_key(claim.name)
        edition = claim.dates.starts.year if "dates" in facts else None
        session = claim.session_start.isoformat() if "dates" in facts and claim.session_start else None
        groups[key].append((edition, session, claim, facts))
    events = []
    days = window_days(base)
    attr = {"venue": "venue", "dates": "dates", "hours": "schedule", "admission": "admission", "features": "features"}
    for key, group in groups.items():
        editions = sorted({(edition, session or "") for edition, session, _, _ in group if edition})
        if not editions:
            rejections.append({"event": group[0][2].name, "reason": "dates_without_current_edition_evidence"})
        for year, session in editions:
            rows = [(claim, facts) for edition, slot, claim, facts in group
                    if (edition == year and (slot or "") == session) or (edition is None and len(editions) == 1)]
            label = max(rows, key=lambda row: max(source_rank(s.url) for s, _ in row[1]["name"]))[0]
            if any("status" in facts for _, facts in rows):
                rejections.append({"event": label.name, "reason": "cancellation_or_postponement_evidence"})
                continue
            selected, refs, flags = {}, {}, []
            for field, attribute in attr.items():
                candidates = [(getattr(claim, attribute), facts[field]) for claim, facts in rows if field in facts]
                if not candidates and field == "features":
                    # Omit unverified promotional copy. The route must still pass A/W.
                    selected["features"] = []
                    continue
                if not candidates:
                    flags.append(f"missing_{field}_evidence")
                    continue
                # For critical terms, retain the strongest publisher(s). A
                # ticket page and an organizer can corroborate a tourism listing.
                rank = lambda row: max(source_rank(s.url) for s, _ in row[1])
                high = max(map(rank, candidates))
                best = [row for row in candidates if rank(row) == high]
                if field != "features" and len({_canonical_fact(field, val, days) for val, _ in best}) > 1:
                    flags.append(f"conflicting_{field}")
                    continue
                if field == "venue" and len({identity(v.address) for v, _ in best if v.address}) > 1:
                    flags.append("conflicting_venue_address")
                    continue
                if field == "venue":
                    best.sort(key=lambda row: (bool(row[0].junction or row[0].entrance), bool(row[0].address)), reverse=True)
                if field == "hours":
                    # Equally supported last-entry restrictions are enforced.
                    deadlines = defaultdict(set)
                    for schedule, _ in best:
                        for day in days:
                            for rule in schedule.for_day(day):
                                if rule.last_entry:
                                    deadlines[day, rule.opens, rule.closes].add(rule.last_entry)
                    if any(len(values) > 1 for values in deadlines.values()):
                        flags.append("conflicting_last_entry")
                        continue
                    best.sort(key=lambda row: sum(x.last_entry is not None for x in row[0].weekly), reverse=True)
                value, citations = best[0]
                selected[attribute] = value
                refs[field] = [ref for _, ref in citations]
            if flags:
                rejections.append({"event": label.name, "reason": "event_evidence_pending", "details": flags})
                continue
            closures = [(claim.venue.closed_through, facts["venue_closure"])
                        for claim, facts in rows if "venue_closure" in facts and
                        identity(claim.venue.name) == identity(selected["venue"].name)]
            if len({day for day, _ in closures}) > 1:
                rejections.append({"event": label.name, "reason": "conflicting_venue_reopening"})
                continue
            closed_through = closures[0][0] if closures else None
            selected["venue"] = selected["venue"].model_copy(update={"closed_through": closed_through})
            if closures:
                refs["venue_closure"] = [ref for _, ref in closures[0][1]]
            if not any(selected["dates"].starts <= day <= selected["dates"].ends and
                       (not closed_through or day > closed_through) and
                       selected["schedule"].for_day(day) for day in days):
                rejections.append({"event": label.name, "reason": "no_open_day_in_window"})
                continue
            refs["name"] = [ref for claim, facts in rows if claim == label for _, ref in facts["name"]]
            event_id = sha256(f"{key}:{year}:{session}".encode()).hexdigest()[:16]
            events.append(Event(id=event_id, name=BUND if key == identity(BUND) else label.name,
                                name_en=label.name_en, category=label.category, district=selected["venue"].district,
                                session_start=datetime.fromisoformat(session) if session else None,
                                citations=refs, **selected))
    return events, rejections
