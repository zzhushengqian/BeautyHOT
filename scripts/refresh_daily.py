#!/usr/bin/env python3
"""Build BeautyHOT's public daily feed from free discovery sources."""
import email.utils, hashlib, html, json, os, re, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/sources.json").read_text(encoding="utf-8"))
UA = "BeautyHOT/1.0 (+https://github.com/zzhushengqian/BeautyHOT)"
BEIJING = timezone(timedelta(hours=8))
CNINFO_SEARCH_URL = "https://www.cninfo.com.cn/new/information/topSearch/query"
CNINFO_ANNOUNCEMENT_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_PDF_BASE = "https://static.cninfo.com.cn/"
HKEX_SEARCH_URL = "https://www1.hkexnews.hk/search/titleSearchServlet.do"
HKEX_PDF_BASE = "https://www.hkexnews.hk"
MODELS_ENDPOINT = "https://models.github.ai/inference/chat/completions"
MODELS_API_VERSION = "2026-03-10"
MODEL_CANDIDATES = [
    name.strip() for name in os.getenv(
        "BEAUTYHOT_MODELS", "openai/gpt-4.1,openai/gpt-4o"
    ).split(",") if name.strip()
]
MODEL_RETRY_DELAYS = (4, 12, 28)
CATEGORY_WORDS = {
    "deals": ["acqui", "funding", "investment", "stake", "merger", "融资", "收购", "投资"],
    "people": ["appoint", "chief", "ceo", "president", "executive", "任命", "离任"],
    "financials": [
        "sales", "revenue", "earnings", "profit", "results", "guidance", "dividend",
        "buyback", "annual report", "quarterly", "interim report", "financial results",
        "财报", "业绩", "年报", "半年报", "半年度报告", "年度报告", "季度报告",
        "业绩预告", "业绩快报", "分红", "利润分配", "回购", "layoff", "lay off", "job cut", "staff reduction", "workforce reduction", "裁员", "缩减岗位", "削减岗位",
    ],
    "regulation": ["regulation", "recall", "fda", "ban", "warning", "监管", "召回"],
    "supply-chain": ["factory", "facility", "ingredient", "packaging", "manufactur", "原料", "工厂"],
    "channels": ["retail", "store", "sephora", "ulta", "tmall", "门店", "渠道"],
    "products": ["launch", "formula", "clinical", "patent", "新品", "研发"],
}
DISCOVERY_TERMS = [
    "beauty", "cosmetics", "skincare", "makeup", "haircare", "fragrance",
    '"personal care"', "acquisition", "funding", "earnings", "CEO", "regulation", "layoffs", "job cuts", "staff reduction", "workforce reduction", "裁员", "削减岗位",
]
OFFICIAL_DISCLOSURE_TERMS = [
    "earnings", "results", "financial results", "annual report", "quarterly", "interim report",
    "guidance", "dividend", "buyback", "acquisition", "appointment", "governance",
    "财报", "业绩", "年报", "半年报", "季报", "业绩预告", "业绩快报", "分红", "回购",
    "收购", "投资", "任命", "离任", "公告", "layoffs", "job cuts", "staff reduction", "workforce reduction", "裁员", "削减岗位",
]
PRIORITY_ENTITY_NAMES = [
    name.lower()
    for names in CONFIG.get("priorityEntities", {}).values()
    for name in names
]
GENERAL_MEDIA_ENTITIES = [
    "beauty", "cosmetic", "skincare", "makeup", "haircare", "fragrance", "personal care",
    "l'oreal", "loreal", "estee lauder", "coty", "shiseido", "puig",
    "unilever", "procter & gamble", "p&g", "lvmh", "sephora", "ulta",
    "beiersdorf", "kao", "kose", "amorepacific", "cosmax", "elf beauty",
    "美妆", "化妆品", "护肤", "彩妆", "香水", "奢侈品美妆", "国货美妆",
    *PRIORITY_ENTITY_NAMES,
]
GENERAL_NEWS_DOMAINS = {"reuters.com", "wwd.com", "voguebusiness.com", "ladymax.cn"}
BEAUTY_RELEVANCE_TERMS = {
    "beauty", "cosmetic", "skincare", "makeup", "haircare", "fragrance", "perfume",
    "personal care", "dermatology", "beauty retail", "美妆", "化妆品", "护肤", "彩妆",
    "香水", "香氛", "个护", "洗护", "美容", "护发", "皮肤", "医美",
    "l'oreal", "loreal", "estee lauder", "guerlain", "lancome", "clinique",
    "la roche-posay", "cerave", "sephora", "ulta", "boots", "watsons", "mac cosmetics",
    "shiseido", "beiersdorf", "coty", "puig", "amorepacific", "cosmax", "kose",
}
IRRELEVANT_CONTEXT_TERMS = {
    "beauty playbook", "job opening", "working student", "sales representative",
    "marketing executive", "finance executive", "makeup artist", "career opportunity",
    "product catalogue", "catalogue",
    "top headlines", "articles", "category archive", "locations", "discover",
    "privacy policy", "cookie policy", "terms of use", "sitemap",
    "隐私政策", "用户协议", "免责声明", "网站地图", "联系我们",
    "招聘", "职位", "实习", "校招", "社招", "诚聘",
}
PERSONNEL_TERMS = [
    "任命", "晋升", "升任", "出任", "就任", "离任", "辞任", "辞职", "卸任",
    "新任", "接任", "接替", "履新", "换帅", "人事变动", "管理层调整",
    "董事长", "总经理", "首席执行官", "CEO", "总裁", "高管", "董事会",
]
PERSONNEL_ACTION_TERMS = [
    "任命", "晋升", "升任", "出任", "就任", "离任", "辞任", "辞职", "卸任",
    "新任", "接任", "接替", "履新", "换帅", "人事变动", "管理层调整",
]
EXCLUDED_TITLE_TERMS = [
    "招聘", "职位", "实习", "校招", "社招", "诚聘",
    "job opening", "hiring", "vacancy", "careers", "internship", "apprentice",
    "offre d'emploi", "emploi", "beauty consultant", "beauty advisor",
    "financial analyst", "part time", "full time", "job details", "stellenanzeige",
    "seasonal associate", "sales and service leader", "skin pro", "(40 hours)",
    "archives", "locations", "discover", "category archive",
]
JOB_ROLE_TERMS = [
    "manager", "director", "assistant", "associate", "specialist", "coordinator", "intern", "apprentice",
]
CHANGE_ACTION_TERMS = [
    "appoint", "promot", "named", "joins", "joined", "resign", "steps down", "leaves",
    "任命", "晋升", "升任", "出任", "就任", "离任", "辞任", "辞职", "卸任",
    "新任", "接任", "接替", "履新", "换帅",
]
LOOKBACK_DAYS = int(os.getenv("BEAUTYHOT_DEDUP_LOOKBACK_DAYS", "30"))
DISCOVERY_LOOKBACK_DAYS = int(os.getenv("BEAUTYHOT_DISCOVERY_LOOKBACK_DAYS", "14"))
MIN_PUBLISH_ITEMS = int(os.getenv("BEAUTYHOT_MIN_PUBLISH_ITEMS", "18"))
MATERIAL_UPDATE_TERMS = [
    "官方", "公告", "确认", "披露", "交易所", "监管", "批准", "完成", "交割",
    "生效", "raised", "completed", "closed", "approved",
    "announced", "confirmed", "official", "filing",
]
ENTITY_ALIASES = {
    "珀莱雅": ["珀莱雅", "proya"],
    "花知晓": ["花知晓", "flower knows"],
}

for names in CONFIG.get("priorityEntities", {}).values():
    for name in names:
        ENTITY_ALIASES.setdefault(name, [name])
for name in CONFIG.get("priorityPersonnelEntities", []):
    ENTITY_ALIASES.setdefault(name, [name])

BEAUTY_RELEVANCE_TERMS.update(
    alias.lower() for aliases in ENTITY_ALIASES.values() for alias in aliases
)

ACTION_GROUPS = {
    "people-chair": ["董事长", "chairman", "chair"],
    "people-ceo": ["首席执行官", "ceo"],
    "people-president": ["总裁", "president"],
    "people-manager": ["总经理", "general manager"],
    "people-appoint": ["任命", "晋升", "升任", "出任", "就任", "新任", "接任", "接替", "履新", "换帅", "appoint", "promot", "named", "joins", "joined"],
    "people-leave": ["离任", "辞任", "辞职", "卸任", "resign", "steps down", "leaves"],
    "deal-acquire": ["收购", "控股", "并购", "acqui", "merger", "stake"],
    "deal-funding": ["融资", "投资", "funding", "investment", "raised"],
    "financials": ["财报", "业绩", "营收", "利润", "revenue", "earnings", "profit", "sales"],
    "product-launch": ["新品", "推出", "上市", "launch"],
    "regulation": ["监管", "处罚", "召回", "recall", "fda", "warning", "ban"],
}

MATERIAL_DISCLOSURE_TERMS = [
    "年度报告", "半年度报告", "季度报告", "业绩预告", "业绩快报", "业绩修正",
    "利润分配", "分红", "回购", "收购", "并购", "重大资产", "对外投资",
    "董事长", "首席执行官", "聘任", "任命", "辞职", "离任", "辞任",
]
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as response:
        return response.read()

def fetch_cninfo_json(url, payload):
    body = urllib.parse.urlencode(payload).encode("utf-8")
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; BeautyHOT/1.0)",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://www.cninfo.com.cn/new/index",
    }
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))

def clean_announcement_title(title):
    return re.sub(r"<[^>]+>", "", html.unescape(title or "")).strip()

def is_material_disclosure(title):
    if any(term in title for term in ("年度报告", "半年度报告", "季度报告")):
        return not any(term in title for term in ("摘要", "英文", "审计", "内控", "募集资金"))
    if "总经理" in title:
        return any(term in title for term in ("聘任", "任命", "辞职", "离任", "辞任", "解聘"))
    return any(term in title for term in MATERIAL_DISCLOSURE_TERMS)

def cninfo_org_id(code):
    results = fetch_cninfo_json(CNINFO_SEARCH_URL, {"keyWord": code, "maxNum": "10"})
    for item in results if isinstance(results, list) else []:
        if str(item.get("code")) == code and item.get("orgId"):
            return str(item["orgId"])
    raise ValueError(f"CNINFO could not resolve organisation id for {code}")

def collect_cninfo_disclosures():
    found = []
    now_bj = datetime.now(timezone.utc).astimezone(BEIJING)
    start_date = (now_bj - timedelta(days=7)).strftime("%Y-%m-%d")
    end_date = now_bj.strftime("%Y-%m-%d")
    for issuer in CONFIG.get("listedDisclosureWatchlist", []):
        code = str(issuer["code"])
        try:
            org_id = cninfo_org_id(code)
            response = fetch_cninfo_json(CNINFO_ANNOUNCEMENT_URL, {
                "tabName": "fulltext", "pageSize": "30", "pageNum": "1", "column": "szse",
                "category": "", "plate": "", "searchkey": "", "secid": "", "trade": "",
                "seDate": f"{start_date}~{end_date}", "stock": f"{code},{org_id}",
                "sortName": "", "sortType": "", "isHLtitle": "true",
            })
        except Exception as exc:
            safe_log(f"warning: CNINFO {issuer['name']} ({code}): {exc}")
            continue
        for announcement in response.get("announcements") or []:
            title = clean_announcement_title(announcement.get("announcementTitle"))
            if not title or not is_material_disclosure(title):
                continue
            try:
                published = datetime.fromtimestamp(int(announcement.get("announcementTime")) / 1000, tz=timezone.utc)
            except (TypeError, ValueError, OverflowError):
                published = datetime.now(timezone.utc)
            pdf_path = (announcement.get("adjunctUrl") or "").lstrip("/")
            if not pdf_path:
                continue
            item_id = hashlib.sha1((code + title + pdf_path).encode()).hexdigest()[:14]
            found.append({
                "id": item_id, "title": title, "titleOriginal": title, "summary": title,
                "why": f"{issuer['name']}（{code}）的法定公告，属于可直接核验的一手披露。",
                "analysis": {"impact": "待 AI 生成：提炼业绩、资本动作或管理层变化对公司经营的影响。", "watch": "待 AI 生成：关注后续业绩说明会、经营数据与市场反馈。"},
                "category": category(title), "source": "巨潮资讯（法定公告）", "sourceTier": "A",
                "verification": "official", "sourceCount": 1, "publishedAt": published.isoformat(),
                "publishedLabel": "最近 7 天", "url": CNINFO_PDF_BASE + pdf_path,
                "companies": [issuer["name"]],
                "tags": [issuer["name"], code, "上市公司公告", "官方信源"],
                "baseScore": 88, "priorityDisclosure": True,
                "signals": {"impact": 10, "magnitude": 9, "china": 10, "novelty": 8, "actionability": 10},
            })
    return found

def clean_hkex_title(title):
    return re.sub(r"\s+", " ", html.unescape(title or "")).strip()

def is_material_hkex_disclosure(title):
    lower = title.lower()
    return any(term in lower for term in (
        "interim results", "annual results", "quarterly results", "interim report", "annual report",
        "profit alert", "profit warning", "buyback", "acquisition", "appointment",
        "resignation", "change in director",
    ))

def hkex_display_title(company, title):
    """Give common HKEX result-document headings a concise Chinese display title."""
    lower = title.lower()
    year_match = re.search(r"(20\d{2})", title)
    year = year_match.group(1) if year_match else ""
    if "interim results" in lower:
        return f"{company}发布{year}年中期业绩" if year else f"{company}发布中期业绩"
    if "interim report" in lower:
        return f"{company}发布{year}年中期报告" if year else f"{company}发布中期报告"
    if "annual results" in lower:
        return f"{company}发布{year}年年度业绩" if year else f"{company}发布年度业绩"
    if "annual report" in lower:
        return f"{company}发布{year}年年度报告" if year else f"{company}发布年度报告"
    return f"{company}：{title}"

def collect_hkex_disclosures():
    """Collect official HKEX documents for monitored Hong Kong-listed groups."""
    found = []
    now_bj = datetime.now(timezone.utc).astimezone(BEIJING)
    from_date = (now_bj - timedelta(days=7)).strftime("%Y%m%d")
    to_date = now_bj.strftime("%Y%m%d")
    for issuer in CONFIG.get("hkexDisclosureWatchlist", []):
        params = {
            "sortDir": "0", "sortByOptions": "DateTime", "category": "0", "market": "SEHK",
            "stockId": str(issuer["stockId"]), "documentType": "", "fromDate": from_date,
            "toDate": to_date, "title": "", "searchType": "0", "t1code": "-2",
            "t2Gcode": "-2", "t2code": "-2", "rowRange": "100", "lang": "E",
        }
        try:
            payload = json.loads(fetch(HKEX_SEARCH_URL + "?" + urllib.parse.urlencode(params)).decode("utf-8"))
            announcements = json.loads(payload.get("result") or "[]")
        except Exception as exc:
            safe_log(f"warning: HKEX {issuer['name']} ({issuer['code']}): {exc}")
            continue
        titles = [clean_hkex_title(item.get("TITLE")) for item in announcements]
        has_interim_results = any("interim results" in item.lower() for item in titles)
        has_annual_results = any("annual results" in item.lower() for item in titles)
        for announcement in announcements:
            title = clean_hkex_title(announcement.get("TITLE"))
            file_link = (announcement.get("FILE_LINK") or "").strip()
            if not title or not file_link or not is_material_hkex_disclosure(title):
                continue
            lower_title = title.lower()
            if ("interim report" in lower_title and has_interim_results) or (
                "annual report" in lower_title and has_annual_results
            ):
                continue
            try:
                published = datetime.strptime(announcement.get("DATE_TIME", ""), "%d/%m/%Y %H:%M").replace(tzinfo=BEIJING)
            except ValueError:
                published = now_bj
            url = file_link if file_link.startswith("http") else HKEX_PDF_BASE + file_link
            item_id = hashlib.sha1((issuer["code"] + title + url).encode()).hexdigest()[:14]
            found.append({
                "id": item_id, "title": hkex_display_title(issuer["name"], title), "titleOriginal": title,
                "summary": f"{issuer['name']}（{issuer['code']}）在港交所披露：{title}。",
                "why": f"{issuer['name']}（{issuer['code']}）的港交所法定公告，属于可直接核验的一手披露。",
                "analysis": {"impact": "待 AI 生成：提炼业绩、资本动作或管理层变化对公司经营的影响。", "watch": "待 AI 生成：关注后续业绩说明会、经营数据与市场反馈。"},
                "category": category(title), "source": "港交所披露易（法定公告）", "sourceTier": "A",
                "verification": "official", "sourceCount": 1, "publishedAt": published.isoformat(),
                "publishedLabel": "最近 7 天", "url": url, "companies": [issuer["name"]],
                "tags": [issuer["name"], issuer["code"], "上市公司公告", "官方信源"],
                "baseScore": 88, "priorityDisclosure": True,
                "signals": {"impact": 10, "magnitude": 9, "china": 10, "novelty": 8, "actionability": 10},
            })
    return found

def collect_ir_disclosures():
    """Collect material releases from monitored company investor-relations pages."""
    found = []
    now_bj = datetime.now(timezone.utc).astimezone(BEIJING)
    for issuer in CONFIG.get("irDisclosureWatchlist", []):
        try:
            page = fetch(issuer["url"]).decode("utf-8", errors="replace")
        except Exception as exc:
            safe_log(f"warning: IR {issuer['name']}: {exc}")
            continue
        for block in re.findall(r'<li class="wd_item">(.*?)</li>', page, flags=re.IGNORECASE | re.DOTALL):
            date_match = re.search(r'<div class="wd_date">\s*([^<]+)', block, flags=re.IGNORECASE)
            link_match = re.search(r'<div class="wd_title">\s*<a href="([^"]+)">\s*(.*?)\s*</a>', block, flags=re.IGNORECASE | re.DOTALL)
            if not date_match or not link_match:
                continue
            title_original = clean_hkex_title(re.sub(r"<[^>]+>", "", link_match.group(2)))
            lower = title_original.lower()
            if not any(term in lower for term in ("financial results", "annual results", "quarterly results", "earnings")):
                continue
            try:
                published = datetime.strptime(date_match.group(1).strip(), "%b %d, %Y").replace(tzinfo=BEIJING)
            except ValueError:
                published = now_bj
            if (now_bj - published).days > 7:
                continue
            quarter = re.search(r"(first|second|third|fourth) quarter (20\d{2})", title_original, re.IGNORECASE)
            if quarter:
                ordinal = {"first": "第一", "second": "第二", "third": "第三", "fourth": "第四"}[quarter.group(1).lower()]
                title = f"逸仙电商发布{quarter.group(2)}年{ordinal}季度财务业绩"
            else:
                title = "逸仙电商发布财务业绩"
            url = html.unescape(link_match.group(1).strip())
            item_id = hashlib.sha1((issuer["code"] + title_original + url).encode()).hexdigest()[:14]
            found.append({
                "id": item_id, "title": title, "titleOriginal": title_original,
                "summary": f"逸仙电商在投资者关系官网发布：{title_original}。",
                "why": f"逸仙电商（{issuer['code']}）的投资者关系公告，属于可直接核验的一手披露。",
                "analysis": {"impact": "待 AI 生成：提炼业绩、资本动作或管理层变化对公司经营的影响。", "watch": "待 AI 生成：关注后续业绩说明会、经营数据与市场反馈。"},
                "category": "financials", "source": "逸仙电商 IR（官方公告）", "sourceTier": "A",
                "verification": "official", "sourceCount": 1, "publishedAt": published.isoformat(),
                "publishedLabel": "最近 7 天", "url": url, "companies": [issuer["name"]],
                "tags": [issuer["name"], issuer["code"], "上市公司公告", "官方信源"],
                "baseScore": 88, "priorityDisclosure": True,
                "signals": {"impact": 10, "magnitude": 9, "china": 10, "novelty": 8, "actionability": 10},
            })
    return found

def category(title):
    lower = title.lower()
    for key, words in CATEGORY_WORDS.items():
        if any(word in lower for word in words): return key
    return "brands"

def signals(title, source):
    lower = title.lower(); cat = category(title)
    impact = 8 if cat in {"deals","financials","regulation"} else 6
    magnitude = 9 if re.search(r"\$|billion|million|亿|%", lower) else 6
    china = 10 if re.search(r"china|chinese|中国|国货|上海|广州|北京", lower) else 3
    novelty = 8 if re.search(r"first|new|launch|appoint|acqui|首次|推出|任命|收购", lower) else 6
    actionability = 8 if cat in {"deals","financials","regulation","channels","supply-chain"} else 6
    return {"impact":impact,"magnitude":magnitude,"china":china,"novelty":novelty,"actionability":actionability}

def excluded_title(title):
    lower = title.lower()
    if any(term.lower() in lower for term in EXCLUDED_TITLE_TERMS):
        return True
    if re.search(r'\b\d+(?:\.\d+)?\s*(?:hours?|hrs?)\b', lower):
        return True
    if re.search(r'\b(?:layoffs?|lay[ -]offs?|job cuts?|cut(?:s|ting)?\b.{0,45}\bjobs?|staff reductions?|workforce reductions?|reduc(?:e|es|ing|tion)\b.{0,45}\b(?:staff|workforce|employees|jobs))\b|裁员|(?:削减|缩减|减少|裁撤).{0,20}(?:岗位|员工|人力)', lower):
        return False
    looks_like_role_listing = any(term in lower for term in JOB_ROLE_TERMS)
    has_change_action = any(term.lower() in lower for term in CHANGE_ACTION_TERMS)
    return looks_like_role_listing and not has_change_action

def is_beauty_relevant_title(title):
    """Keep media discovery focused on beauty, not broad consumer or job coverage."""
    lower = re.sub(r"\s+", " ", (title or "").lower()).strip()
    if not lower or any(term in lower for term in IRRELEVANT_CONTEXT_TERMS):
        return False
    if re.search(r"\b(?:p\s*&\s*g|procter\s*&\s*gamble)\b|宝洁", lower) and re.search(r'lay[ -]?offs?|job cuts?|cut(?:s|ting)?\b.{0,45}\bjobs?|workforce|staff reduction|裁员|削减|缩减|重组', lower):
        return True
    return any(term in lower for term in BEAUTY_RELEVANCE_TERMS)
def has_chinese_title(item):
    """Only publish an English-origin item after a Chinese display title exists."""
    title = item.get("title", "")
    original = item.get("titleOriginal", "")
    return len(re.findall(r"[\u4e00-\u9fff]", title)) >= 2 or len(re.findall(r"[\u4e00-\u9fff]", original)) >= 2

def compact_text(value):
    return re.sub(r"[\W_]+", "", (value or "").lower())

def item_text(item):
    parts = [
        item.get("title", ""),
        item.get("summary", ""),
        item.get("why", ""),
        " ".join(item.get("companies") or []),
        " ".join(item.get("tags") or []),
    ]
    return " ".join(str(part) for part in parts if part)

def item_entities(item):
    text = item_text(item).lower()
    entities = set()
    for canonical, aliases in ENTITY_ALIASES.items():
        if any(alias.lower() in text for alias in aliases):
            entities.add(canonical.lower())
    for name in item.get("companies") or []:
        if name:
            entities.add(str(name).lower())
    for entity in item.get("entities") or []:
        if isinstance(entity, dict) and entity.get("name"):
            entities.add(str(entity["name"]).lower())
    return entities

def item_actions(item):
    text = item_text(item).lower()
    actions = {item.get("category", "brands")}
    for group, terms in ACTION_GROUPS.items():
        if any(term.lower() in text for term in terms):
            actions.add(group)
    return actions

def shingles(text, size=3):
    compact = compact_text(text)
    if not compact:
        return set()
    if len(compact) <= size:
        return {compact}
    return {compact[i:i + size] for i in range(len(compact) - size + 1)}

def similarity(left, right):
    a = shingles(item_text(left))
    b = shingles(item_text(right))
    if not a or not b:
        return 0
    return len(a & b) / len(a | b)

def is_material_update(item, previous):
    text = item_text(item).lower()
    previous_text = item_text(previous).lower()
    if any(term.lower() in text for term in MATERIAL_UPDATE_TERMS):
        if not any(term.lower() in previous_text for term in MATERIAL_UPDATE_TERMS):
            return True
    if previous.get("verification") != "official" and item.get("verification") == "official":
        return True
    if previous.get("sourceTier") != "A" and item.get("sourceTier") == "A":
        return True
    return False

def same_event(item, previous):
    if item.get("url") and item.get("url") == previous.get("url"):
        return True
    def clean_title(value):
        value = re.sub(r"\s*[-–—|｜]\s*(?:36氪|36kr|界面新闻|第一财经|聚美丽|品观|wwd|happi)\s*$", "", value or "", flags=re.IGNORECASE)
        return compact_text(value)
    title = clean_title(item.get("titleOriginal") or item.get("title"))
    previous_title = clean_title(previous.get("titleOriginal") or previous.get("title"))
    if title and title == previous_title:
        # 法定公告的标题常是通用的“2026年半年度报告”。只有标题相同还不能
        # 说明是同一事件，必须同时属于同一家公司；否则会让不同公司的财报互相去重。
        title_entities = item_entities(item)
        previous_title_entities = item_entities(previous)
        if not title_entities or not previous_title_entities:
            return True
        if title_entities & previous_title_entities:
            return True
    if item.get("category") != previous.get("category"):
        return False
    entities = item_entities(item)
    previous_entities = item_entities(previous)
    shared_entities = entities & previous_entities
    if not shared_entities:
        return False
    overlap = similarity(item, previous)
    shared_actions = item_actions(item) & item_actions(previous)
    if len(shared_entities) >= 2 and shared_actions and overlap >= 0.08:
        return True
    if shared_actions and overlap >= 0.30:
        return True
    if overlap >= 0.55:
        return True
    return False

def collect_direct_rss():
    """Discover public, dated headlines directly from verified publisher RSS feeds."""
    sources = [
        ("Global Cosmetics News", "https://www.globalcosmeticsnews.com/feed/"),
        ("Premium Beauty News", "https://www.premiumbeautynews.com/spip.php?page=backend&id_rubrique=1&lang=en"),
        ("Global Cosmetic Industry", "https://www.gcimagazine.com/rss"),
    ]
    now = datetime.now(timezone.utc)
    found = []
    for name, url in sources:
        try:
            root = ET.fromstring(fetch(url))
        except Exception as exc:
            safe_log(f"warning: RSS {name}: {exc}")
            continue
        source = {"name": name, "tier": "C"}
        for entry in root.findall("./channel/item")[:25]:
            title = html.unescape(entry.findtext("title") or "").strip()
            link = (entry.findtext("link") or "").strip()
            try:
                published = email.utils.parsedate_to_datetime(entry.findtext("pubDate") or "").astimezone(timezone.utc)
            except Exception:
                continue
            if not title or not link or excluded_title(title) or not is_beauty_relevant_title(title):
                continue
            if published < now - timedelta(days=DISCOVERY_LOOKBACK_DAYS) or published > now:
                continue
            item_id = hashlib.sha1((title + name).encode()).hexdigest()[:14]
            found.append({"id": item_id, "title": title, "titleOriginal": title, "summary": title,
                "why": "该消息来自公开行业媒体，请查看原始来源了解详情。",
                "analysis": {"impact": "待进一步分析。", "watch": "关注原始来源与后续进展。"},
                "category": category(title), "source": name, "sourceTier": "C", "verification": "reported",
                "sourceCount": 1, "publishedAt": published.isoformat(), "publishedLabel": "媒体原始发布时间",
                "url": link, "companies": [], "tags": [name, "媒体 RSS"], "baseScore": 60,
                "signals": signals(title, source)})
    return found

def load_history(current_date, lookback_days=LOOKBACK_DAYS):
    archive = ROOT / "data/archive"
    if not archive.exists():
        return []
    history = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    for path in sorted(archive.glob("*.json"), reverse=True):
        if path.stem == "index" or path.stem == current_date:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for item in payload.get("items") or []:
            try:
                published = datetime.fromisoformat(item.get("publishedAt", "").replace("Z", "+00:00"))
            except Exception:
                published = cutoff
            if published >= cutoff:
                history.append(item)
    return history

def safe_log(message):
    try:
        print(message)
    except UnicodeEncodeError:
        print(message.encode("ascii", "backslashreplace").decode("ascii"))


def remove_historical_duplicates(items, current_date):
    history = load_history(current_date)
    if not history:
        return items
    kept = []
    dropped = 0
    for item in items:
        duplicate = next((old for old in history if same_event(item, old)), None)
        if duplicate and not is_material_update(item, duplicate):
            dropped += 1
            safe_log(f"dedup: dropped repeat '{item.get('title')}' seen as '{duplicate.get('title')}'")
            continue
        kept.append(item)
    safe_log(f"dedup: removed {dropped} historical repeats")
    return kept


def supplement_from_previous_feed(items):
    """Keep a temporary source outage from collapsing an otherwise useful feed."""
    if len(items) >= MIN_PUBLISH_ITEMS:
        return items
    try:
        previous = json.loads((ROOT / "data/latest.json").read_text(encoding="utf-8"))
    except Exception:
        return items
    cutoff = datetime.now(timezone.utc) - timedelta(days=DISCOVERY_LOOKBACK_DAYS)
    supplemented = list(items)
    for candidate in previous.get("items") or []:
        title = candidate.get("title", "")
        if excluded_title(title):
            continue
        is_priority = candidate.get("priorityDisclosure") or candidate.get("priorityPersonnel")
        if not is_priority and not is_beauty_relevant_title(title):
            continue
        try:
            published = datetime.fromisoformat(candidate.get("publishedAt", "").replace("Z", "+00:00"))
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if not is_priority and published < cutoff:
            continue
        if any(same_event(candidate, existing) for existing in supplemented):
            continue
        supplemented.append(candidate)
        if len(supplemented) >= MIN_PUBLISH_ITEMS:
            break
    safe_log(f"feed fallback: retained {len(supplemented) - len(items)} recent verified items")
    return supplemented

def collect_priority_personnel():
    found = []
    terms = " OR ".join(PERSONNEL_TERMS)
    for entity in CONFIG.get("priorityPersonnelEntities", []):
        query = f'"{entity}" 美妆 ({terms}) when:30d'
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({
            "q": query, "hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"
        })
        try:
            root = ET.fromstring(fetch(url))
        except Exception as exc:
            print(f"warning: personnel {entity}: {exc}")
            continue
        for entry in root.findall("./channel/item")[:6]:
            raw_title = html.unescape(entry.findtext("title") or "").strip()
            title = re.sub(r"\s+-\s+[^-]+$", "", raw_title).strip()
            # Some feeds append a permanent site slogan after a vertical bar; it
            # must not make an otherwise generic retail event look beauty-related.
            title = re.split(r"\s*[|｜]\s*", title, maxsplit=1)[0].strip()
            link = (entry.findtext("link") or "").strip()
            lower = title.lower()
            if not title or not link or excluded_title(title):
                continue
            if entity.lower() not in lower or not any(term.lower() in lower for term in PERSONNEL_ACTION_TERMS):
                continue
            try:
                published = email.utils.parsedate_to_datetime(
                    entry.findtext("pubDate") or ""
                ).astimezone(timezone.utc)
            except Exception:
                published = datetime.now(timezone.utc)
            source_name = (entry.findtext("source") or "公开媒体报道").strip()
            item_id = hashlib.sha1((title + entity).encode()).hexdigest()[:14]
            found.append({
                "id": item_id,
                "title": title,
                "titleOriginal": title,
                "summary": title,
                "why": f"{entity}属于国内重点美妆集团，人事与组织变化可能影响品牌战略和经营执行。",
                "category": "people",
                "source": source_name,
                "sourceTier": "C",
                "verification": "reported",
                "sourceCount": 1,
                "publishedAt": published.isoformat(),
                "publishedLabel": "最近 30 天",
                "url": link,
                "companies": [entity],
                "tags": [entity, "重点人事监测", "媒体报道"],
                "baseScore": 72,
                "priorityPersonnel": True,
                "signals": {"impact":10,"magnitude":8,"china":10,"novelty":9,"actionability":9},
            })
    return found

def collect():
    found = collect_cninfo_disclosures() + collect_hkex_disclosures() + collect_ir_disclosures() + collect_direct_rss()
    now_utc = datetime.now(timezone.utc)
    for source in CONFIG["queries"]:
        is_listed_official = source.get("kind") == "listed-company-official"
        source_terms = source.get("keywords") or (
            OFFICIAL_DISCLOSURE_TERMS if is_listed_official else DISCOVERY_TERMS
        )
        source_terms = list(source_terms) + ["layoffs", "job cuts", "staff reduction", "workforce reduction", "裁员", "削减岗位"]
        keywords = " OR ".join(f'"{term}"' if " " in term and not str(term).startswith("\"") else str(term) for term in source_terms)
        issuer = source.get("issuer")
        issuer_query = f'"{issuer}" ' if issuer else ""
        query = f'site:{source["domain"]} {issuer_query}({keywords}) when:{DISCOVERY_LOOKBACK_DAYS}d'
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({
            "q": query,
            "hl": source.get("hl", "en-US"),
            "gl": source.get("gl", "US"),
            "ceid": source.get("ceid", "US:en"),
        })
        try: root = ET.fromstring(fetch(url))
        except Exception as exc:
            print(f"warning: {source['name']}: {exc}"); continue
        for entry in root.findall("./channel/item")[:12]:
            raw_title = html.unescape(entry.findtext("title") or "").strip()
            title = re.sub(r"\s+-\s+[^-]+$", "", raw_title).strip()
            title = re.split(r"\s*[|｜]\s*", title, maxsplit=1)[0].strip()
            link = (entry.findtext("link") or "").strip()
            if not title or not link or excluded_title(title) or not is_beauty_relevant_title(title):
                continue
            try: published = email.utils.parsedate_to_datetime(entry.findtext("pubDate") or "").astimezone(timezone.utc)
            except Exception: published = now_utc
            if published < now_utc - timedelta(days=DISCOVERY_LOOKBACK_DAYS):
                continue
            sig = signals(title, source)
            item_id = hashlib.sha1((title + source["domain"]).encode()).hexdigest()[:14]
            found.append({
                "id": item_id, "title": title, "titleOriginal": title, "summary": title,
                "why": "该事件进入今日公开信源候选池，后续将结合行业影响、信源等级和中国相关性生成编辑分析。",
                "analysis": {
                    "impact": "待 AI 生成：判断它影响品牌、渠道、资本、人事或监管的哪一环。",
                    "watch": "待 AI 生成：观察是否有官方确认、财务数据、渠道反馈或后续交易节点。",
                },
                "category": category(title), "source": source["name"], "sourceTier": source["tier"],
                "verification": "official" if source["tier"] == "A" else "reported",
                "sourceCount": 1, "publishedAt": published.isoformat(),
                "publishedLabel": f"最近 {DISCOVERY_LOOKBACK_DAYS} 天", "url": link,
                "companies": [issuer] if issuer else [],
                "tags": [source["name"], "官方信源" if source["tier"] == "A" else "自动采集"],
                "baseScore": 60, "signals": sig
            })
    found.extend(collect_priority_personnel())
    dedup = {}
    for item in sorted(found, key=lambda x:x["publishedAt"], reverse=True):
        key = re.sub(r"\W+", "", item["title"].lower())[:80]
        # 同一报告期的法定公告标题往往完全一致；按公司分组，避免把不同上市
        # 公司的半年报在候选池中先一步合并掉。
        if item.get("priorityDisclosure"):
            company_key = "|".join(sorted(item_entities(item)))
            if company_key:
                key = f"{key}|{company_key}"
        dedup.setdefault(key, item)
    candidates = []
    for item in dedup.values():
        if not any(same_event(item, other) for other in candidates):
            candidates.append(item)
    selected = []
    selected.extend([item for item in candidates if item.get("priorityDisclosure")][:24])
    selected_ids = {item["id"] for item in selected}
    selected.extend([item for item in candidates if item.get("priorityPersonnel") and item["id"] not in selected_ids][:12])
    selected_ids = {item["id"] for item in selected}
    selected.extend([item for item in candidates if item["sourceTier"] == "A" and item["id"] not in selected_ids][:16])
    selected_ids = {item["id"] for item in selected}
    selected.extend([item for item in candidates if item["sourceTier"] == "B" and item["id"] not in selected_ids][:8])
    selected_ids = {item["id"] for item in selected}
    selected.extend(item for item in candidates if item["id"] not in selected_ids)
    return sorted(selected[:40], key=lambda x:x["publishedAt"], reverse=True)

def request_model(token, prompt):
    """Run one bounded translation request with model fallback and rate-limit retries."""
    last_error = None
    for model in MODEL_CANDIDATES:
        for attempt in range(len(MODEL_RETRY_DELAYS) + 1):
            body = json.dumps({
                "model": model,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": "You are a careful Chinese beauty-business editor. Return valid JSON only."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.1,
                "max_tokens": 1200,
            }).encode()
            req = urllib.request.Request(
                MODELS_ENDPOINT,
                data=body,
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "User-Agent": UA,
                    "X-GitHub-Api-Version": MODELS_API_VERSION,
                },
            )
            try:
                return json.loads(fetch_request(req))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:240]
                last_error = RuntimeError(f"{model}: HTTP {exc.code}: {detail}")
                retryable = exc.code == 429 or 500 <= exc.code < 600
                if retryable and attempt < len(MODEL_RETRY_DELAYS):
                    delay = MODEL_RETRY_DELAYS[attempt]
                    safe_log(f"translation: {model} HTTP {exc.code}; retrying in {delay}s")
                    time.sleep(delay)
                    continue
                break
            except Exception as exc:
                last_error = exc
                break
    raise last_error or RuntimeError("No GitHub Models candidate is configured")


def enrich(items):
    token = os.getenv("GITHUB_TOKEN")
    if not token or not items:
        return items
    enriched = []
    for original in items:
        # Chinese-source headlines do not consume model quota.
        if has_chinese_title(original):
            enriched.append(original)
            continue
        prompt = (
            "Translate and edit this one verified beauty-industry candidate into Simplified Chinese. "
            "Return only {item:{...}} JSON. Keep only these fields inside item: id, title, summary, why, analysis, "
            "companies, tags, category. title must be Chinese (max 36 Chinese characters); summary and why must be "
            "Chinese (max 70 characters each); analysis must be {impact,watch} in Chinese. Do not invent facts, dates, "
            "people, numbers, companies, or URLs. Candidate: "
            + json.dumps(original, ensure_ascii=False)
        )
        try:
            response = request_model(token, prompt)
            content = response["choices"][0]["message"]["content"].strip()
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.IGNORECASE)
            result = json.loads(content)
            generated = result.get("item") if isinstance(result, dict) else None
            if not isinstance(generated, dict):
                raise ValueError("Model response has no item object")
            item = dict(original)
            for key in ("title", "summary", "why", "analysis", "companies", "tags", "category"):
                if key in generated and generated[key]:
                    item[key] = generated[key]
            item["titleOriginal"] = original.get("titleOriginal") or original.get("title", "")
            enriched.append(item)
        except Exception as exc:
            safe_log(f"warning: translation fallback for '{original.get('title', '')}': {exc}")
            enriched.append(original)
        # Keep well below the GitHub Models burst limit.
        time.sleep(1.2)
    return enriched
def fetch_request(req):
    with urllib.request.urlopen(req, timeout=90) as response: return response.read()

def main():
    now = datetime.now(timezone.utc)
    current_date = now.astimezone(BEIJING).date().isoformat()
    items = [
        item for item in enrich(collect())
        if not excluded_title(item.get("title", ""))
        and (
            item.get("priorityDisclosure")
            or item.get("priorityPersonnel")
            or is_beauty_relevant_title(item.get("title", ""))
        )
    ]
    items = remove_historical_duplicates(items, current_date)
    if not items: raise SystemExit("No candidates collected; existing feed preserved")
    payload = {"date":current_date,"generatedAt":now.isoformat(),"items":items}
    data = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    (ROOT / "data/latest.json").write_text(data, encoding="utf-8")
    archive = ROOT / "data/archive"; archive.mkdir(parents=True, exist_ok=True)
    (archive / f"{payload['date']}.json").write_text(data, encoding="utf-8")
    dates = sorted(
        (path.stem for path in archive.glob("*.json") if path.stem != "index"),
        reverse=True,
    )
    archive_index = json.dumps(
        {"generatedAt": now.isoformat(), "dates": dates},
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    (archive / "index.json").write_text(archive_index, encoding="utf-8")
    print(f"wrote {len(items)} items")
if __name__ == "__main__": main()
