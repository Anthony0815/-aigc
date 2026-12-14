import base64
import html as html_lib
import re
import time
import urllib.parse
import urllib.request

LAST_ERROR = ""
_CACHE = {}
_CACHE_TTL = 600

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

_TAG = re.compile(r"<[^>]+>")
_DATE_PREFIX = re.compile(r"^\d{4}年\d{1,2}月\d{1,2}日\s*")
_SPACE = re.compile(r"\s+")

_BAD_DOMAINS = (
    "game", "4399", "7k7k", "taobao", "tmall", "jd.com",
    "douyin", "tiktok", "youtube.com", "appstore", "apk",
)
_BAD_TITLES = ("游戏", "跑酷", "下载", "破解", "优惠券", "直播", "免费玩")
_GOOD_DOMAINS = (
    "baike.baidu.com", "wikipedia.org", "zhihu.com", "kepu", "cas.cn",
    "gov.cn", "edu.cn", "museum", "xinhuanet.com", "people.com.cn",
    "cctv.com", "chinanews.com", "thepaper.cn", "guokr.com", "ctrip.com",
)


def _clean(text):
    text = html_lib.unescape(_TAG.sub("", text))
    text = _SPACE.sub(" ", text).strip()
    return _DATE_PREFIX.sub("", text)


def _real_url(link):
    if "bing.com/ck/a" not in link:
        return link
    try:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
        raw = qs.get("u", [""])[0]
        if raw.startswith("a1"):
            raw = raw[2:]
        raw += "=" * (-len(raw) % 4)
        return base64.urlsafe_b64decode(raw).decode("utf-8", "ignore") or link
    except Exception:
        return link


def _search_once(query, limit=3, timeout=7):
    global LAST_ERROR
    query = (query or "").strip()
    if not query:
        LAST_ERROR = "empty query"
        return []
    url = (
        "https://cn.bing.com/search?q="
        + urllib.parse.quote(query)
        + "&mkt=zh-CN&setlang=zh-CN"
    )
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": UA,
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept": "text/html,application/xhtml+xml",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            page = resp.read().decode("utf-8", "ignore")
    except Exception as exc:
        LAST_ERROR = "%s: %s" % (type(exc).__name__, exc)
        return []

    candidates, seen = [], set()
    for block in re.findall(r'<li class="b_algo".*?</li>', page, re.S):
        m_title = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S)
        m_link = re.search(r'<h2[^>]*>.*?<a[^>]*href="([^"]+)"', block, re.S)
        m_snip = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        if not m_title or not m_link:
            continue
        title = _clean(m_title.group(1))
        link = _real_url(html_lib.unescape(m_link.group(1)))
        if not title or not link.startswith("http"):
            continue
        if any(b in link.lower() for b in _BAD_DOMAINS):
            continue
        if any(b in title for b in _BAD_TITLES):
            continue
        key = urllib.parse.urlparse(link).netloc + title
        if key in seen:
            continue
        seen.add(key)
        snippet = _clean(m_snip.group(1)) if m_snip else ""
        domain = urllib.parse.urlparse(link).netloc.lower()
        domain = domain[4:] if domain.startswith("www.") else domain
        score = 0
        if any(g in domain for g in _GOOD_DOMAINS):
            score += 2
        if len(snippet) >= 40:
            score += 1
        candidates.append(
            {
                "title": title[:90],
                "url": link,
                "domain": domain,
                "snippet": snippet[:180],
                "_score": score,
            }
        )

    candidates.sort(key=lambda r: -r["_score"])
    results, domains = [], set()
    for row in candidates:
        if row["domain"] in domains:
            continue
        results.append(row)
        domains.add(row["domain"])
        if len(results) >= limit:
            break
    if len(results) < limit:
        for row in candidates:
            if row in results:
                continue
            results.append(row)
            if len(results) >= limit:
                break

    for row in results:
        row.pop("_score", None)
    LAST_ERROR = "" if results else "no results"
    return results


def search(query, limit=3, timeout=7):
    global LAST_ERROR
    query = (query or "").strip()
    if not query:
        return []
    key = (query, limit)
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < _CACHE_TTL:
        return [dict(row) for row in cached[1]]
    results = _search_once(query, limit, timeout)
    if not results:
        time.sleep(0.8)
        results = _search_once(query, limit, timeout)
    if results:
        _CACHE[key] = (time.time(), [dict(row) for row in results])
        LAST_ERROR = ""
    elif not LAST_ERROR:
        LAST_ERROR = "no results"
    return results
