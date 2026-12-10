"""Evidence-bound value scoring for experiential (not functional) discovery.

Distances from the spine are recall/discoverability proxies only. The detour term
and all eligibility bands use the verified walking-path increment.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import math
import re
from collections import Counter

from src.services.opening_hours import parse_opening_intervals, shanghai_time
from src.services.opening_hours_evaluator import OpeningHoursEvaluator
from .lab_maps import ADJACENT, CATEGORY_TYPES, distance


@dataclass(frozen=True)
class DiscoveryPolicy:
    weights: dict = field(default_factory=lambda: {
        'relevance': .30, 'novelty': .25, 'quality': .30, 'context': .15, 'detour': .10})
    novelty_weights: dict = field(default_factory=lambda: {
        'user_novelty': .30, 'place_uniqueness': .45, 'discovery_value': .25})
    minimum_score: float = .57
    minimum_rating: float = 3.5
    normal_rating: float = 4.2
    high_rating: float = 4.5
    short_minutes: float = 3
    preferred_minutes: float = 15
    normal_max_minutes: float = 25
    willing_max_minutes: float = 30
    explicit_max_minutes: float = 45
    detour_scale_minutes: float = 25
    distinctive_min: float = .56
    conditional_relevance: float = .72
    long_relevance: float = .80
    long_quality: float = .85
    corridor_m: int = 950
    extended_corridor_m: int = 1500
    candidate_limit: int = 12
    path_limit: int = 4
    fallback_path_limit: int = 6
    brand_search_limit: int = 2
    target_detour_share: float = .60
    exploration_bonus: float = .035
    mass_brand_penalty: float = .12
    recent_seconds: int = 2700
    recent_limit: int = 6

    def __post_init__(self):
        for values, expected, subtotal in (
            (self.weights, {'relevance','novelty','quality','context','detour'}, {'relevance','novelty','quality','context'}),
            (self.novelty_weights, {'user_novelty','place_uniqueness','discovery_value'}, {'user_novelty','place_uniqueness','discovery_value'}),
        ):
            if (set(values)!=expected or any(not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=1 for v in values.values())
                    or not math.isclose(sum(values[k] for k in subtotal),1.,abs_tol=1e-6)):
                raise ValueError('invalid_discovery_weights')
        if not (0<=self.minimum_score<=1 and 0<self.minimum_rating<self.normal_rating<self.high_rating<5
                and 0<self.short_minutes<self.preferred_minutes<self.normal_max_minutes<=self.willing_max_minutes<=self.explicit_max_minutes
                and self.detour_scale_minutes>0 and 0<=self.target_detour_share<=1
                and 1<=self.path_limit<=self.fallback_path_limit<=self.candidate_limit<=12
                and 0<=self.brand_search_limit<=4 and 180<=self.corridor_m<=self.extended_corridor_m<=3000):
            raise ValueError('invalid_discovery_policy')

    @classmethod
    def configured(cls):
        path=Path(__file__).with_name('serendipity_policy.json')
        return cls(**json.loads(path.read_text(encoding='utf-8'))) if path.exists() else cls()

    def max_detour(self, prefs):
        limit = prefs.get('extra_walk_limit_minutes')
        if prefs.get('explicit_long_detour'):
            maximum = self.explicit_max_minutes
        else:
            maximum = self.willing_max_minutes if prefs.get('willing_detour') else self.normal_max_minutes
        return min(maximum, limit) if isinstance(limit, (int, float)) and limit >= 0 else maximum

    def corridor(self, prefs):
        return self.extended_corridor_m if self.max_detour(prefs) > self.normal_max_minutes else self.corridor_m


DEFAULT_POLICY = DiscoveryPolicy()
WEIGHTS = DEFAULT_POLICY.weights

# Deliberately curated, non-exhaustive aliases. Local heritage brands are not
# penalized merely for operating several shops. The lexicon is not a quality label.
MASS_BRANDS = {
    '瑞幸咖啡': ('瑞幸', 'luckin coffee', 'luckincoffee', 'luckin'),
    '蜜雪冰城': ('蜜雪冰城', '蜜雪', 'mixue'),
    '星巴克': ('星巴克', 'starbucks'),
    '库迪咖啡': ('库迪', 'cotti coffee', 'cotti'),
    'Manner': ('manner coffee', 'mannercoffee', 'manner'),
    'M stand': ('m stand', 'mstand'),
    'Tims': ('tims天好咖啡', 'tims coffee', 'tim hortons', 'tims'),
    "Peet's 咖啡": ("peet's", 'peets coffee', '皮爷咖啡'),
    '% Arabica': ('%arabica', '拉比卡咖啡', 'arabica coffee'),
    '挪瓦咖啡': ('挪瓦', 'nowwa coffee', 'nowwa'),
    '幸运咖': ('幸运咖', 'lucky cup'),
    '茶百道': ('茶百道', 'chabaidao'),
    '古茗': ('古茗', 'good me', 'goodme'),
    '喜茶': ('喜茶', 'heytea'),
    '奈雪的茶': ('奈雪的茶', '奈雪', 'nayuki'),
    '沪上阿姨': ('沪上阿姨',), '霸王茶姬': ('霸王茶姬', 'chagee'),
    '一点点': ('一点点', '1点点', '1点點'), 'CoCo都可': ('coco都可', 'coco奶茶', 'coco fresh tea'),
    '益禾堂': ('益禾堂',), '书亦烧仙草': ('书亦烧仙草',), '泸溪河': ('泸溪河',),
    '肯德基': ('肯德基', 'kfc'), '麦当劳': ('麦当劳', "mcdonald's", 'mcdonalds'),
    '汉堡王': ('汉堡王', 'burger king'), '德克士': ('德克士', 'dicos'),
    '华莱士': ('华莱士',), '必胜客': ('必胜客', 'pizza hut'),
    '达美乐': ('达美乐', "domino's", 'dominos'),
    '赛百味': ('赛百味', 'subway'), '萨莉亚': ('萨莉亚', 'saizeriya'),
    '老乡鸡': ('老乡鸡',), '真功夫': ('真功夫',), '永和大王': ('永和大王',),
    '和府捞面': ('和府捞面',), '杨国福': ('杨国福',), '张亮麻辣烫': ('张亮麻辣烫',),
    '海底捞': ('海底捞',), '吉野家': ('吉野家', 'yoshinoya'),
    '名创优品': ('名创优品', 'miniso'), '优衣库': ('优衣库', 'uniqlo'),
    'ZARA': ('zara',), 'H&M': ('h&m',), '无印良品': ('无印良品', 'muji'),
}
LOCAL_BRANDS = {
    '光明邨': ('光明邨', '光明村大酒家'), '沈大成': ('沈大成',),
    '杏花楼': ('杏花楼',), '王家沙': ('王家沙',), '小绍兴': ('小绍兴',),
    '鲜得来': ('鲜得来',), '大壶春': ('大壶春',), '德兴馆': ('德兴馆',),
    '功德林': ('功德林',), '哈尔滨食品厂': ('哈尔滨食品厂',),
    '国际饭店西饼屋': ('国际饭店西饼屋',), '邵万生': ('邵万生',),
    '立丰食品': ('立丰食品',), '泰康食品': ('泰康食品',),
}

# Concrete provider attributes, not adjectives in shop names or invented reviews.
# Stronger site-specific evidence is required to make a mass-chain exception.
FEATURE_TERMS = (
    '独立书店', '二手书', '古籍', '旧书', '原版书', '珍本', '艺术书籍', '独立出版',
    '非遗', '老字号', '百年老店', '历史建筑', '保护建筑', '故居', '博物馆', '美术馆',
    '艺术展览', '画廊', '艺术空间', '工作室', '原创设计', '设计师品牌', '手工艺',
    '手作体验', '手工制作', '古着', '中古', '自家烘焙', '自烘焙', '咖啡烘焙工坊',
    '手冲咖啡', '精品咖啡', '单品咖啡', '本帮菜', '上海菜', '传统小吃', '现做生煎',
    'vintage', 'independent bookstore', 'secondhand books', 'specialty coffee',
    'coffee roastery', 'art gallery', 'handcrafted', 'designer studio','现场音乐','黑胶唱片','手工调酒','精酿啤酒',
)
EXCEPTION_TERMS = (
    '历史建筑', '保护建筑', '非遗', '博物馆', '美术馆', '独立展览', '艺术展览',
    '咖啡烘焙工坊', '品牌博物馆', 'coffee roastery',
)
WEAK_FEATURE_TERMS = {'本帮菜','上海菜','传统小吃','工作室','精品咖啡','specialty coffee'}
GENERIC = {
    '咖啡', 'coffee', '咖啡厅', '咖啡馆', '餐饮服务', '餐厅', '中餐厅', '西餐厅', '餐饮',
    '小吃', '甜品', '奶茶', '茶饮', '冷饮店', '书店', '购书', '购物服务', '专卖店',
    '服装', '服装店', '工艺品', '珠宝首饰工艺品', '美食', '网红', '人气', '推荐',
    '环境好', '好吃', '好喝', '特色', '小众', '宝藏', '装修', '休闲', '适合拍照',
    'wifi', '停车', '停车场', '外卖', '连锁', '营业', '未知', '旗舰店',
    '提拉米苏','美式咖啡','冰美式','拿铁','拿铁咖啡','卡布奇诺','蛋糕','面包','桃酥','板栗酥',
    '冰淇淋','冰激凌','柠檬水','奶油','牛肉','薯条','鹅肝','黄油','三文鱼','意面','披萨','点心',
    'latte','espresso','americano','cappuccino','cake','bread','ice cream','tea',
}
FOOD = {'restaurant', 'snack', 'cafe', 'dessert'}


def clamp(value):
    return max(0., min(1., float(value)))


def rating_of(row):
    try:
        value = float(row.get('rating'))
        return value if math.isfinite(value) and 0 <= value <= 5 else None
    except (TypeError, ValueError):
        return None


def base_name(name):
    """Strip ordinary Amap branch/status suffixes, not arbitrary words."""
    return re.sub(r'\s*[（(][^()（）]{1,50}(?:店|分店|旗舰店|暂停营业|已关闭|已停业|已歇业)[）)]\s*$', '',
                  str(name or '')).strip()


def _brand_key(name):
    return re.sub(r'[^a-z0-9\u3400-\u9fff]', '', str(name or '').casefold())


def _alias_matches(name, alias):
    text = str(name or '').strip().casefold()
    alias = alias.casefold()
    if re.search(r'[\u3400-\u9fff]', alias):
        return text.startswith(alias)
    # Avoid matching e.g. a name beginning with "subway..." as an English word.
    return bool(re.match(re.escape(alias) + r'(?![a-zA-Z0-9])', text))


def lexicon_brand(row):
    for category, dictionary in (('mass_chain', MASS_BRANDS), ('local_featured', LOCAL_BRANDS)):
        for name, aliases in dictionary.items():
            for value in (row.get('brand'), row.get('name')):
                if any(_alias_matches(value, alias) for alias in (name, *aliases)):
                    return {'category': category, 'name': name, 'key': _brand_key(name),
                            'source': 'brand_lexicon', 'evidence': [str(value)]}
    return None


def grounded_quotes(row, quotes, fields):
    """Return only verbatim provider attribute snippets. A model may judge, not add facts."""
    output = []
    for q in quotes or []:
        if not isinstance(q, dict) or q.get('field') not in fields:
            continue
        field_name, quote = q['field'], q.get('quote')
        if not isinstance(quote, str) or not quote.strip():
            continue
        for owner in (row, row.get('supplemental_detail') or {}):
            value = owner.get(field_name)
            if isinstance(value, str) and quote in value:
                if q not in output:
                    output.append({'field': field_name, 'quote': quote})
                break
    return output


def feature_evidence(row, semantic=None):
    signals = []
    for owner in (row, row.get('supplemental_detail') or {}):
        for key in ('tags', 'type'):
            value = str(owner.get(key) or '')
            for term in FEATURE_TERMS:
                if term.casefold() in value.casefold():
                    signal = {'field': key, 'quote': term, 'source': 'provider_attribute',
                              'strength':'weak' if term in WEAK_FEATURE_TERMS else 'concrete'}
                    if signal not in signals:
                        signals.append(signal)
    # Permit the existing LLM to identify less common specific tags, but not to
    # infer a treasure shop from its name, ordinary typecode or generic marketing.
    for q in grounded_quotes(row, (semantic or {}).get('feature_evidence'), {'tags', 'type'}):
        quote = q['quote'].strip()
        parts = [p.strip().casefold() for p in re.split('[;,；，|/]', quote) if p.strip()]
        if q['field'] == 'tags' and len(quote) >= 3 and parts and all(p not in GENERIC and p not in WEAK_FEATURE_TERMS for p in parts):
            if not any(t.casefold() in quote.casefold() for t in ('网红', '宝藏', '人气', '推荐', '环境好', '好吃', '好喝')):
                signals.append({**q, 'source': 'semantic_attribute_judgment','strength':'semantic'})
    return signals


def has_potential_features(row):
    # Keep ambiguous chains for one semantic evaluation only when there is
    # plausible evidence of a special experience in the supplied attributes.
    return bool(feature_evidence(row)) or any(
        len(t.strip()) >= 3 and t.strip().casefold() not in GENERIC
        for t in re.split('[;,；，|/]', str(row.get('tags') or '')) if t.strip())


def brand_profile(row, semantic=None):
    known = lexicon_brand(row)
    if known:
        return known
    if row.get('brand_observation'):
        return row['brand_observation']
    semantic = semantic or {}
    quotes = grounded_quotes(row, semantic.get('brand_evidence'), {'name', 'brand', 'tags', 'type'})
    attrs = ' '.join(str(row.get(k) or '') for k in ('tags', 'type'))
    name = semantic.get('brand_name') or row.get('brand') or base_name(row.get('name'))
    if not isinstance(name, str) or not _brand_key(name) or not any(
        _brand_key(name) in _brand_key(row.get(k)) for k in ('name', 'brand', 'tags')
    ):
        name = base_name(row.get('name'))
    category, source = 'unknown', 'insufficient_evidence'
    evidence = []
    if any(x in attrs for x in ('独立书店', '独立品牌', '独立经营', '独立设计师')):
        category, source, evidence = 'independent', 'provider_attribute', [attrs]
    elif any(x in attrs for x in ('上海老字号', '上海本地品牌', '上海本土品牌')):
        category, source, evidence = 'local_featured', 'provider_attribute', [attrs]
    elif semantic.get('brand_category') == 'local_featured' and any(
        q['field'] in ('tags','type') and '上海' in q['quote']
        and any(term in q['quote'] for term in ('本土','本地','老字号','创立','起源')) for q in quotes):
        category,source,evidence='local_featured','semantic_attribute_judgment',quotes
    elif semantic.get('brand_category') == 'independent' and any(
        q['field'] in ('tags','type') and '独立' in q['quote']
        and any(term in q['quote'] for term in ('经营','运营','品牌','书店','工作室','设计师')) for q in quotes):
        category,source,evidence='independent','semantic_attribute_judgment',quotes
    elif semantic.get('brand_category') == 'mass_chain' and quotes:
        # A recognized chain from the model is a cautious *inference* used to
        # avoid a bad push, not a provider-verified brand fact.
        category, source, evidence = 'mass_chain', 'semantic_inference', quotes
    return {'category': category, 'name': name, 'key': _brand_key(name),
            'source': source, 'evidence': evidence or quotes}


def branch_search_query(row, brand):
    if brand['source'] in ('brand_lexicon', 'provider_attribute', 'map_branch_search','semantic_attribute_judgment'):
        return None
    name = base_name(row.get('name'))
    if brand['source'] == 'semantic_inference' or name != row.get('name') or '连锁' in str(row.get('tags') or ''):
        return brand['name'] if len(brand['name']) >= 2 else None
    return None


def map_brand_observation(row, brand, matches):
    """Positive multi-branch evidence only; a search miss cannot prove independence."""
    key = brand['key']
    unique = []
    for hit in matches:
        if not hit or not hit.get('location') or _brand_key(base_name(hit.get('name'))) != key:
            continue
        if all(distance(hit['location'], old['location']) >= 150 for old in unique):
            unique.append(hit)
    observation = {'query': brand['name'], 'distinct_store_count': len(unique),
                   'matches': [{'poi_id': x.get('poi_id'), 'name': x.get('name'),
                                'address': x.get('address')} for x in unique[:10]]}
    # At least five spatially separate same-brand shops in Shanghai is a
    # conservative widespread-chain proxy, not proof of nationwide scale.
    if len(unique) >= 5:
        brand = {**brand, 'category': 'mass_chain', 'source': 'map_branch_search',
                 'evidence': [observation]}
    else:
        brand = {**brand, 'map_observation': observation}
    return brand


def explicit_brand_request(brand, prefs, request_text=''):
    if brand['category'] != 'mass_chain' or not brand['key']:
        return False
    aliases = MASS_BRANDS.get(brand['name'], ()) + (brand['name'],)
    for clause in re.split(r'[，,。；;！？!?\n]', (prefs.get('text') or '') + '\n' + (request_text or '')):
        lower = clause.casefold()
        if re.search(r'不想|不要|不去|不喝|不吃|排除|避开|拒绝|别|不推荐|\b(?:avoid|not|don.t|no|never)\b', lower):
            continue
        if re.search(r'想(?:去|喝|吃|找|要)|希望(?:去|找|推荐)|找(?:一下|家|到)?|需要|就去|\b(?:want|need|find|looking for|take me)\b', lower):
            if any(alias.casefold() in lower for alias in aliases if alias):
                return True
    return False


_NEED_TERMS = {
    'restaurant': r'早餐|午饭|午餐|晚饭|晚餐|吃饭|正餐|餐厅|夜宵|宵夜|饿了|肚子饿|填饱肚子|\b(?:breakfast|lunch|dinner|meal|restaurant|hungry)\b',
    'snack': r'小吃|点心|生煎|\bsnacks?\b',
    'cafe': r'咖啡|\b(?:coffee|caf[eé])\b',
    'dessert': r'下午茶|甜品|甜点|奶茶|冰淇淋|\b(?:dessert|bubble tea|afternoon tea)\b',
    'bookshop': r'书店|买书|\b(?:bookshop|bookstore|books)\b',
    'craft': r'文创|手工艺|饰品|\b(?:crafts?|souvenirs?)\b',
    'fashion': r'服装|古着|衣服|\b(?:fashion|clothes|vintage)\b',
    'art': r'美术馆|画廊|艺术展|\b(?:art gallery|art exhibition)\b',
    'architecture': r'建筑|\barchitecture\b',
    'photography': r'拍照|摄影|\bphotography\b',
    'nightlife': r'酒吧|餐酒馆|夜间体验|现场音乐|\b(?:bar|live music|nightlife)\b',
}


def requested_needs(text):
    """Conservative, explicit current-need extraction for direct chat requests."""
    needs = set()
    for clause in re.split(r'[,，。；;！？!?\n]', text or ''):
        if re.search(r'不想|不要|不去|不喝|不吃|排除|避开|拒绝|别|不推荐|\b(?:avoid|not|don.t|no|never)\b', clause, re.I):
            continue
        if not re.search(r'(?:现在|马上|这会儿|当下|一会儿|待会儿|接下来).*(?:想|要|找|喝|吃|需|去)|想(?:去|喝|吃|找|买|看)|需要|饿了|渴了|找(?:一家|个|点)|\b(?:want|need|looking for|find me|craving)\b', clause, re.I):
            continue
        needs.update(c for c, pattern in _NEED_TERMS.items() if re.search(pattern, clause, re.I))
    return sorted(needs)


def explicit_detour_limit(text):
    """Honor explicit numerical walking limits and opt-in without guessing one."""
    for clause in re.split(r'[,，。；;！？!?\n]', text or ''):
        if not re.search(r'绕行|额外(?:步行|走)|多走|\b(?:detour|extra walk)', clause, re.I):
            continue
        if re.search(r'不愿意|不能接受|不想|不要|\b(?:unwilling|not willing|don.t want)\b',clause,re.I):
            continue
        if re.search(r'(?<!不)超过|以上|至少|更久|\b(?:more than|at least)\b',clause,re.I) and not re.search(r'不超过|最多|以内|至多|\b(?:up to|at most)\b',clause,re.I):
            continue
        if re.search(r'最多|不超过|以内|至多|愿意|可以|接受|\b(?:up to|at most|willing|can|limit)\b', clause, re.I):
            match = re.search(r'(\d{1,2})\s*(?:分钟|mins?\b|minutes?\b)', clause, re.I)
            if match:return int(match.group(1))
            if re.search(r'半个?小时|\bhalf an hour\b',clause,re.I):return 30
    return None


def long_detour_opt_in(text):
    limit=explicit_detour_limit(text)
    if limit is not None:return limit>25
    for clause in re.split(r'[,，。；;！？!?\n]', text or ''):
        if re.search(r'不愿意|不能接受|不想|不要|\b(?:unwilling|not willing|don.t want)\b',clause,re.I):
            continue
        if re.search(r'愿意|可以|接受|\b(?:willing|can|accept)\b',clause,re.I):
            if re.search(r'绕远|走远一些|较远探索|远距离探索|半个?小时以上|\b(?:longer detour|walk farther|walk further)\b',clause,re.I):
                return True
            if re.search(r'绕行|多走|额外(?:步行|走)|\b(?:detour|extra walk)',clause,re.I):
                match=re.search(r'(?:超过\s*(\d{1,2})\s*分钟|(\d{1,2})\s*分钟以上)',clause,re.I)
                if match and int(match.group(1) or match.group(2))>=25:return True
    return False


def effective_relevance(category, prefs):
    if category in prefs.get('exclude', []):
        return 0.
    need = prefs.get('current_need') or []
    if category in need:
        return 1.
    if category in prefs.get('include', []):
        return .65 if need else 1.
    if prefs.get('adjacent', True) and any(category in ADJACENT.get(x, []) for x in prefs.get('include', [])):
        return .5
    if not prefs.get('include') and not need and category in CATEGORY_TYPES:
        return .65  # Open exploration: a neutral prior, not an explicit match.
    return 0.


def _business_datetime(clock):
    return shanghai_time(datetime.fromtimestamp(clock, timezone.utc))


def today_hours(row):
    raw=row.get('opentime_today')
    # Some Amap rows separate two complete numeric intervals by spaces
    # (not semicolons). Normalize only that unambiguous boundary.
    if isinstance(raw,str):
        return re.sub(r'(?<=\d:\d{2})\s+(?=\d{1,2}:\d{2}\s*[-–—~至])',';',raw.strip())
    return raw


def opening_at(row, when):
    if row.get('open_status') == 'closed':
        return 'closed'
    raw = today_hours(row)
    fetched = row.get('retrieved_at') or row.get('hours_observed_at')
    try:
        observed = shanghai_time(datetime.fromisoformat(fetched))
    except (TypeError, ValueError):
        return 'unknown'
    when = shanghai_time(when)
    if observed.date() == when.date():
        if raw in ('全天营业', '24小时营业', '24小时'):
            return 'open'
        if raw in ('休息', '今日休息', '今日不营业', '暂停营业', '全天不营业'):
            return 'closed'
    # Today's overnight interval can establish next-morning *open*, but
    # cannot establish tomorrow's schedule or known closure.
    if when.date() == observed.date() + timedelta(days=1):
        minute = when.hour * 60 + when.minute + when.second / 60
        if any(start > end > minute for start, end in (parse_opening_intervals(raw) or [])):
            return 'open'
    return OpeningHoursEvaluator().evaluate_open_status(raw, when, fetched_at=fetched).value.lower()


def closed_through_window(row, clock, minutes):
    """Safe early filter when the entire same-day arrival window is known closed."""
    start = _business_datetime(clock)
    end = start + timedelta(minutes=minutes)
    if start.date() != end.date() or opening_at(row, start) != 'closed' or opening_at(row, end) != 'closed':
        return False
    intervals = parse_opening_intervals(today_hours(row))
    if not intervals:
        return row.get('open_status') == 'closed' or row.get('opentime_today') in (
            '休息', '今日休息', '今日不营业', '暂停营业', '全天不营业')
    a = start.hour*60 + start.minute + start.second/60
    b = end.hour*60 + end.minute + end.second/60
    windows = [(lo, hi) for lo, hi in intervals if lo < hi]
    for lo, hi in intervals:
        if lo > hi:
            windows.extend([(lo, 1440), (0, hi)])
    return not any(lo <= b and hi > a for lo, hi in windows)


# The meal windows bias categories, they do not forbid others. Non-food stays
# broadly eligible across periods (known open after dark is still eligible).
MEALS = {
    'breakfast': {'restaurant': .80, 'snack': .96, 'cafe': .88, 'dessert': .59,'nightlife':.36},
    'lunch': {'restaurant': .98, 'snack': .85, 'cafe': .65, 'dessert': .55,'nightlife':.45},
    'afternoon_tea': {'restaurant': .56, 'snack': .74, 'cafe': .98, 'dessert': .95,'bookshop':.88,'craft':.85,'fashion':.82,'art':.82,'nightlife':.57},
    'dinner': {'restaurant': .98, 'snack': .80, 'cafe': .56, 'dessert': .65,'nightlife':.91},
    'late_night': {'restaurant': .88, 'snack': .95, 'cafe': .42, 'dessert': .68,'nightlife':.98,'photography':.76},
    'early_morning': {'restaurant': .53, 'snack': .68, 'cafe': .52, 'dessert': .42},
    'between_meals': {'restaurant': .67, 'snack': .78, 'cafe': .79, 'dessert': .73},
}


def meal_period(when):
    hour = when.hour + when.minute / 60
    if 7 <= hour < 10:
        return 'breakfast'
    if 10 <= hour < 14:
        return 'lunch'
    if 14 <= hour < 17:
        return 'afternoon_tea'
    if 17 <= hour < 20:
        return 'dinner'
    if hour >= 20 or hour < 3:
        return 'late_night'
    if hour < 7:
        return 'early_morning'
    return 'between_meals'


def time_context(row, prefs, clock, eta_minutes, semantic=None, request_text='', basis='estimated'):
    current = _business_datetime(clock)
    when = current + timedelta(minutes=max(0, eta_minutes))
    period = meal_period(when)
    status = opening_at(row, when)
    need = set(prefs.get('current_need') or [])
    category = row['category']
    value = MEALS[period].get(category, .65 if 9 <= when.hour < 21 else .51)
    if status == 'open':
        value += .035
    if category in need:
        value = max(value, .97)
    # The earlier semantic estimate may be used only in the same time period.
    estimated_period = (row.get('estimated_context') or {}).get('meal_period')
    fit = (semantic or {}).get('context_fit')
    if fit is not None and estimated_period == period and category not in need:
        value = .8*value + .2*clamp(fit)
    if status == 'closed':
        value = 0.
    elif status=='unknown':
        # Missing evidence lowers confidence, not eligibility by itself.
        value=max(0,value-(.04 if category in need else .08))
    return {'current_local_time': current.isoformat(), 'arrival_local_time': when.isoformat(),
            'arrival_minutes': round(max(0, eta_minutes), 2), 'time_basis': basis,
            'meal_period': period, 'open_at_arrival': status, 'opening_hours_observed_at': row.get('retrieved_at') or row.get('hours_observed_at'),
            'current_need': sorted(need), 'request_text': request_text or '',
            'context_fit': clamp(value)}


def history_entry(item, action, clock):
    row = item.get('row', {})
    brand = item.get('brand') or brand_profile(row)
    return {'node_id': item.get('node_id'), 'poi_id': item.get('poi_id') or row.get('poi_id'),
            'category': item.get('category') or row.get('category'), 'tags': row.get('tags') or '',
            'name': row.get('name'), 'brand_key': brand['key'], 'brand_category': brand['category'],
            'action': action, 'at': clock, 'extra_minutes': item.get('detour', {}).get('extra_minutes')}


def references(s):
    original_ids = {x['node_id'] for x in s.get('original', [])} | {x['node_id'] for x in s.get('roles',[]) if x['role']=='optional_experience'}
    output = []
    for nid in original_ids:
        n = s['nodes'].get(nid, {})
        row = {key: n.get('attributes', {}).get(key, {}).get('value') for key in ('category', 'tags', 'brand')}
        row.update(name=n.get('name'), poi_id=n.get('provider_id'), action='known')
        row['brand_key'] = brand_profile(row)['key']
        output.append(row)
    for record in s.get('history', []):
        n = s['nodes'].get(record.get('node_id'), {})
        row = {'name': n.get('name'), 'category': n.get('attributes', {}).get('category', {}).get('value'),
               'tags': n.get('attributes', {}).get('tags', {}).get('value') or '', **record}
        row['brand_key'] = row.get('brand_key') or brand_profile(row)['key']
        if row.get('intent')=='functional_request':
            row['action']='known'
        elif row.get('action')=='later':
            row['action']='shown'  # Saving for later conveys exposure, not dislike.
        output.append(row)
    # In the walk UI, shown/passed cards live in discovery_log, not history.
    # Treat exposure as familiarity, never as a positive preference signal.
    for entry in s.get('discovery_log', {}).values():
        n = s['nodes'].get(entry.get('node_id'), {})
        attrs = n.get('attributes', {})
        row = {'name': n.get('name'), 'poi_id': n.get('provider_id'),
               'category': attrs.get('category', {}).get('value'), 'tags': attrs.get('tags', {}).get('value') or '',
               **entry, 'action': 'shown'}
        row['brand_key'] = row.get('brand_key') or brand_profile(row)['key']
        output.append(row)
    return output


def _tokens(value):
    return {t.strip().casefold() for t in re.split('[;；,，|/]', str(value or '')) if t.strip() and t.strip().casefold() not in GENERIC}


def score(row, prefs, semantic, reference, extra, weights=None, timing=None, *, policy=DEFAULT_POLICY, context=None):
    """S = .30R + .25N + .30Q + .15C - .10D, with separately exposed N parts."""
    weights = weights or policy.weights
    cat = effective_relevance(row['category'], prefs)
    r = .4*cat + .6*semantic['relevance'] if semantic else cat
    feedback = sum(.05 if x.get('action') == 'accept' else -.05 if x.get('action') == 'reject'
                   else -.02 if x.get('action') == 'later' else 0 for x in reference if x.get('category') == row['category'])
    r = clamp(r + max(-.15, min(.15, feedback)))
    if row['category'] in (prefs.get('current_need') or []):
        r=max(r,.9)
    brand = brand_profile(row, semantic)
    signals = feature_evidence(row, semantic)
    # Base familiarity does not reward an unfamiliar name as proof of quality.
    known_brand = any(brand['key'] and brand['key'] == x.get('brand_key') for x in reference)
    known_category = any(x.get('category') == row['category'] for x in reference)
    own = _tokens(row.get('tags'))
    other = set().union(*(_tokens(x.get('tags')) for x in reference))
    nu = .22 if known_brand else (.42 if known_category else .58)
    if own and not known_brand:
        nu += .17 * len(own - other) / len(own)
    if any(x.get('poi_id') and x['poi_id'] == row.get('poi_id') for x in reference):
        nu = .05

    strong = [x for x in signals if x['source'] == 'provider_attribute' and x.get('strength')=='concrete']
    semantic_features=[x for x in signals if x['source']=='semantic_attribute_judgment']
    special = any(any(t.casefold() in x['quote'].casefold() for t in EXCEPTION_TERMS)
                  for x in signals)
    np = {'mass_chain': .10, 'local_featured': .58, 'independent': .40, 'unknown': .24}[brand['category']]
    if any(x.get('strength')=='weak' for x in signals):np=max(np,.42)
    if strong:
        np = max(np, min(.94, .70 + .075*(len({x['quote'] for x in strong})-1)))
    if (strong or semantic_features) and semantic and semantic.get('distinctiveness') is not None:
        # An LLM can refine supported evidence; cap weaker, semantic-only tags.
        np = max(np, min(.91 if strong else .69, .42 + .48*clamp(semantic['distinctiveness'])))
    if brand['category'] == 'mass_chain':
        np = min(np, .72 if special else .22)
    experience_evidence = bool(strong or (semantic_features and np >= policy.distinctive_min) or brand['category'] == 'local_featured')

    geo = row.get('route_context') or {}
    gap = geo.get('gap_m')
    access=geo.get('access_geometry')
    if access and access.get('verified'):
        # Entrance position plus actual access path's relationship to the
        # main street; a costly crossing alone is not a hidden location.
        nd=clamp(.48*clamp((access['entry_gap_m']-15)/280)
                 +.37*clamp(access['off_spine_m']/300)
                 +.15*float(bool(access.get('side_street'))))
        discovery_basis='verified_entry_and_access_path'
    else:
        nd = clamp((gap-20)/450) if gap is not None else .15
        discovery_basis='spine_lateral_offset_proxy' if gap is not None else 'unknown_offset_prior'
    novelty_parts = {'user_novelty': clamp(nu), 'place_uniqueness': clamp(np), 'discovery_value': nd}
    novelty = sum(policy.novelty_weights[k]*v for k, v in novelty_parts.items())

    rating = rating_of(row)
    if rating is None:
        # Unknown rating: bounded evidence-based prior, never a fabricated
        # rating and never the same as an observed zero-star business.
        q = .40 + (.24 if experience_evidence else 0) + (.05 if strong and row.get('address') and row.get('typecode') else 0)
        quality_basis = 'attribute_proxy_rating_unknown'
    elif rating < policy.minimum_rating:
        q = .50*rating/policy.minimum_rating
        quality_basis = 'amap_rating_below_minimum'
    elif rating < policy.normal_rating:
        q = .53 + .24*(rating-policy.minimum_rating)/(policy.normal_rating-policy.minimum_rating)
        quality_basis = 'amap_rating_conditional'
    elif rating < policy.high_rating:
        q = .78 + .12*(rating-policy.normal_rating)/(policy.high_rating-policy.normal_rating)
        quality_basis = 'amap_rating'
    else:
        q = .90 + .10*(rating-policy.high_rating)/(5-policy.high_rating)
        quality_basis = 'amap_high_rating'
    context = context or row.get('estimated_context') or {'context_fit': .60, 'open_at_arrival': 'unknown'}
    parts = {'relevance': r, 'novelty': clamp(novelty), 'quality': clamp(q),
             'context': clamp(context['context_fit']), 'detour': clamp(extra/policy.detour_scale_minutes)}
    value = sum(weights[k]*v*(-1 if k == 'detour' else 1) for k, v in parts.items())
    explicit = explicit_brand_request(brand, prefs, context.get('request_text', ''))
    penalty = policy.mass_brand_penalty if brand['category'] == 'mass_chain' and not explicit else 0.
    return {'algorithm': 'serendipity_v2', 'score': round(value, 5), 'metrics': parts, 'weights': dict(weights),
            'novelty_components': novelty_parts, 'novelty_weights': dict(policy.novelty_weights),
            'discovery_value_basis': discovery_basis,
            'brand': brand, 'brand_penalty': penalty, 'explicit_brand_request': explicit,
            'feature_evidence': signals, 'experience_evidence': experience_evidence,
            'chain_exception_evidence': special, 'rating_missing': rating is None,
            'quality_basis': quality_basis, 'time_context': context, 'semantic_used': bool(semantic),
            'detour_cost_basis':'verified_path_increment' if 'verified' in context.get('time_basis','') else 'shortlist_estimate_only'}


def early_value_filter(row, prefs, policy=DEFAULT_POLICY, request_text=''):
    rating = rating_of(row)
    if rating is not None and rating < policy.minimum_rating:
        return 'rating_below_minimum'
    brand = brand_profile(row)
    if brand['category'] == 'mass_chain' and not explicit_brand_request(brand, prefs, request_text) and not has_potential_features(row):
        return 'mass_chain_without_exception_evidence'
    return None


def detour_band(extra, policy=DEFAULT_POLICY):
    if extra <= policy.short_minutes:
        return f'0_{policy.short_minutes:g}'
    if extra <= policy.preferred_minutes:
        return f'{policy.short_minutes:g}_{policy.preferred_minutes:g}'
    if extra <= policy.normal_max_minutes:
        return f'{policy.preferred_minutes:g}_{policy.normal_max_minutes:g}'
    return f'over_{policy.normal_max_minutes:g}'


def value_filter(row, parts, prefs, extra=None, policy=DEFAULT_POLICY):
    """Hard gates independent of the ranking and timing scheduler."""
    metrics = parts['metrics']
    rating = rating_of(row)
    if rating is not None and rating < policy.minimum_rating:
        return 'rating_below_minimum'
    if parts['brand']['category'] == 'mass_chain' and not (parts['chain_exception_evidence'] or parts['explicit_brand_request']):
        return 'mass_chain_without_exception_evidence'
    if parts['time_context'].get('open_at_arrival') == 'closed' and extra is not None:
        return 'known_closed_at_arrival'
    distinctive = parts['experience_evidence'] and parts['novelty_components']['place_uniqueness'] >= policy.distinctive_min
    explicit_need = row['category'] in parts['time_context'].get('current_need', []) or parts['explicit_brand_request']
    if rating is not None and rating < policy.normal_rating and not (distinctive and metrics['relevance'] >= policy.conditional_relevance):
        return 'mid_rating_requires_distinctiveness_and_interest'
    if not (distinctive or explicit_need or (rating is not None and rating >= policy.high_rating and metrics['relevance'] >= .85)):
        return 'insufficient_experience_evidence'
    if extra is None:
        return None
    if extra > policy.max_detour(prefs):
        return 'requires_explicit_long_detour_request' if extra > policy.normal_max_minutes and policy.max_detour(prefs) == policy.normal_max_minutes else 'extra_walk_limit'
    if extra > policy.preferred_minutes and not (metrics['relevance'] >= policy.long_relevance and metrics['quality'] >= policy.long_quality and distinctive):
        return 'long_detour_requires_high_quality_interest_and_distinctiveness'
    if extra <= policy.short_minutes and not (distinctive or explicit_need):
        return 'short_detour_without_clear_experience'
    if parts['score'] - parts['brand_penalty'] < policy.minimum_score:
        return 'below_minimum_recommendation_value'
    return None


def _recent_exposures(reference, clock, policy):
    # One exposure per POI / node; use the display clock, not the feedback clock.
    seen = set()
    recent = []
    for x in sorted((x for x in reference if x.get('action') == 'shown' and x.get('at') is not None),
                    key=lambda x: (x['at'],x.get('bundle_index',0)), reverse=True):
        key = x.get('poi_id') or x.get('node_id')
        if not key or key in seen or not 0 <= clock-x['at'] <= policy.recent_seconds:
            continue
        seen.add(key)
        recent.append(x)
        if len(recent) >= policy.recent_limit:
            break
    return recent


def highly_similar(a,b):
    if a.get('category')!=b.get('category'):return False
    left,right=_tokens(a.get('tags')),_tokens(b.get('tags'))
    # One generic/common tag is not enough to establish high similarity.
    return len(left & right)>=2 and len(left & right)/len(left | right)>=.75


def rerank(items, reference, clock, policy=DEFAULT_POLICY, limit=2, selection_adjustment=None, avoid_recent_bundle=False):
    """Separate selection utility: never change S or lower the minimum gate."""
    recent = _recent_exposures(reference, clock, policy)
    selected = []
    pending = list(items)
    skipped = []
    while pending and len(selected) < limit:
        past = [history_entry(x, 'shown', clock) for x in reversed(selected)] + recent
        comparison=past[:1]
        if avoid_recent_bundle:
            # A carousel is one event, not an ordered stream of assumed
            # views. Deduplicate against every member of the preceding event
            # and members already selected for the current bundle.
            last_bundle=recent[0].get('bundle_id') if recent else None
            previous=[x for x in recent if x.get('bundle_id')==last_bundle] if last_bundle else recent[:1]
            comparison=[history_entry(x,'shown',clock) for x in selected]+previous
        costs = [x['extra_minutes'] for x in past if isinstance(x.get('extra_minutes'), (float, int))]
        share = sum(policy.short_minutes < c <= policy.normal_max_minutes for c in costs) / len(costs) if costs else 0.
        ranked = []
        for item in pending:
            brand = item['brand']
            extra = item['detour']['extra_minutes']
            same_brand = bool(brand['key'] and any(x.get('brand_key')==brand['key'] for x in comparison))
            if same_brand and not item.get('explicit_brand_request'):
                skipped.append({'poi_id': item['poi_id'], 'name': item['row']['name'], 'reason': 'consecutive_same_brand'})
                continue
            current_need=item['category'] in item.get('time_context',{}).get('current_need',[])
            if any(highly_similar(item['row'],x) for x in comparison) and not (current_need or item.get('explicit_brand_request')):
                skipped.append({'poi_id':item['poi_id'],'name':item['row']['name'],'reason':'consecutive_high_similarity'})
                continue
            repeat_brand = sum(bool(brand['key'] and x.get('brand_key') == brand['key']) for x in past)
            category = item['category']
            tags = _tokens(item['row'].get('tags'))
            similarities = []
            for old in past:
                old_tags = _tokens(old.get('tags'))
                overlap = len(tags & old_tags)/len(tags | old_tags) if tags and old_tags else 0.
                similarities.append((.065 if old.get('category') == category else 0.) + .055*overlap)
            diversity_penalty = min(.18, .075*repeat_brand + max(similarities, default=0.))
            # A mild preference when below target, never a quota or a reason
            # to push anything that failed the quality/value gates.
            bonus = 0.
            if share < policy.target_detour_share and policy.short_minutes < extra <= policy.normal_max_minutes:
                bonus = policy.exploration_bonus * (1. if extra <= policy.preferred_minutes else .35)
            utility = item['score'] - item.get('brand_penalty', 0) - diversity_penalty + bonus
            timing_bonus=selection_adjustment(item) if selection_adjustment else 0.
            ranked.append({**item, 'selection_score': round(utility, 5),
                           'selection_priority': round(utility+timing_bonus,5),
                           'diversity': {'penalty': round(diversity_penalty, 5), 'exploration_bonus': round(bonus, 5),
                                         'recent_detour_share': round(share, 4), 'target_detour_share': policy.target_detour_share}})
        if not ranked:
            break
        eligible=[x for x in ranked if x['selection_score']>=policy.minimum_score]
        best = max(eligible or ranked, key=lambda x: (x['selection_priority'], x['score'], x.get('timing_score', 0)))
        if best['selection_score'] < policy.minimum_score:
            skipped.extend({'poi_id': x['poi_id'], 'name': x['row']['name'], 'reason': 'below_value_after_diversity'} for x in ranked)
            break
        selected.append(best)
        pending = [x for x in pending if x['node_id'] != best['node_id']]
    selected_ids = {x['poi_id'] for x in selected}
    unique = {(x['poi_id'], x['reason']): x for x in skipped if x['poi_id'] not in selected_ids}
    return selected, list(unique.values())


def evaluation(items, prefs, policy=DEFAULT_POLICY):
    """Comparable offline proxies, not measurements of actual user enjoyment."""
    count = len(items)
    def mean(values):
        return round(sum(values)/len(values), 4) if values else None
    ratings = [rating_of(x['row']) for x in items]
    extras = [x['detour']['extra_minutes'] for x in items]
    # Same deterministic brand/feature evidence definition for every experiment arm.
    measured = [score({k:v for k,v in x['row'].items() if k not in ('brand_observation','supplemental_detail')},
                      prefs, None, [], x['detour']['extra_minutes'], policy=policy) for x in items]
    return {'count': count,
            'low_rating_count': sum(r is not None and r < policy.minimum_rating for r in ratings),
            'low_rating_share': mean([r is not None and r < policy.minimum_rating for r in ratings]),
            'mass_chain_count': sum(x['brand']['category'] == 'mass_chain' for x in measured),
            'mass_chain_share': mean([x['brand']['category'] == 'mass_chain' for x in measured]),
            'mass_chain_classified_count':sum((x.get('brand') or brand_profile(x['row']))['category']=='mass_chain' for x in items),
            'rating_unknown_count': sum(r is None for r in ratings),
            'mean_rating_known_only': mean([r for r in ratings if r is not None]),
            'mean_place_uniqueness_proxy': mean([x['novelty_components']['place_uniqueness'] for x in measured]),
            'mean_category_interest_match': mean([effective_relevance(x['category'], prefs) for x in items]),
            'mean_relevance_score':mean([x['metrics']['relevance'] for x in items if 'relevance' in x.get('metrics',{})]),
            'mean_extra_minutes': mean(extras),
            'moderate_detour_share': mean([policy.short_minutes < e <= policy.normal_max_minutes for e in extras]),
            'preferred_detour_share': mean([policy.short_minutes < e <= policy.preferred_minutes for e in extras]),
            'detour_bands': dict(Counter(detour_band(e, policy) for e in extras)),
            'categories': dict(Counter(x['category'] for x in items)),
            'distinct_categories': len({x['category'] for x in items}),
            'distinct_brand_keys': len({x['brand']['key'] for x in measured if x['brand']['key']}),
            'consecutive_high_similarity':sum(highly_similar(a['row'],b['row']) for a,b in zip(items,items[1:])),
            'consecutive_same_brand': sum(bool(a['brand']['key'] and a['brand']['key'] == b['brand']['key']) for a,b in zip(measured, measured[1:]))}
