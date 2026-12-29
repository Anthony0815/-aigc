import base64
import html as html_lib
import json
import re
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser

LAST_ERROR = ""
_CACHE = {}
_CACHE_TTL = 600
ENGINES = ("bing", "so", "toutiao")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

_TAG = re.compile(r"<[^>]+>")
_SCRIPT = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S)
_DATE_PREFIX = re.compile(r"^\d{4}年\d{1,2}月\d{1,2}日\s*")
_SPACE = re.compile(r"\s+")
_CJK_SPACE = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")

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
    text = html_lib.unescape(_TAG.sub("", _SCRIPT.sub(" ", text)))
    text = _SPACE.sub(" ", text).strip()
    text = _CJK_SPACE.sub("", text)
    return _DATE_PREFIX.sub("", text)


def _fetch(url, timeout):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "ignore")


def _domain(link):
    dom = urllib.parse.urlparse(link).netloc.lower()
    return dom[4:] if dom.startswith("www.") else dom


def _passes(link, title):
    if not link.startswith("http") or not title:
        return False
    if any(b in link.lower() for b in _BAD_DOMAINS):
        return False
    if any(b in title for b in _BAD_TITLES):
        return False
    return True


def _row(title, link, snippet):
    domain = _domain(link)
    score = 0
    if any(g in domain for g in _GOOD_DOMAINS):
        score += 2
    if len(snippet) >= 40:
        score += 1
    if domain in ("so.com", "m.so.com") or domain.endswith("toutiao.com"):
        score -= 1
    return {
        "title": title[:90],
        "url": link,
        "domain": domain,
        "snippet": snippet[:180],
        "_score": score,
    }


def _rank(candidates, limit):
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
    return results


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


def _search_bing(query, limit=3, timeout=7):
    url = (
        "https://cn.bing.com/search?q="
        + urllib.parse.quote(query)
        + "&mkt=zh-CN&setlang=zh-CN"
    )
    page = _fetch(url, timeout)
    candidates, seen = [], set()
    for block in re.findall(r'<li class="b_algo".*?</li>', page, re.S):
        m_title = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S)
        m_link = re.search(r'<h2[^>]*>.*?<a[^>]*href="([^"]+)"', block, re.S)
        m_snip = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        if not m_title or not m_link:
            continue
        title = _clean(m_title.group(1))
        link = _real_url(html_lib.unescape(m_link.group(1)))
        if not _passes(link, title):
            continue
        key = _domain(link) + title
        if key in seen:
            continue
        seen.add(key)
        snippet = _clean(m_snip.group(1)) if m_snip else ""
        candidates.append(_row(title, link, snippet))
    return _rank(candidates, limit)


def _search_so(query, limit=3, timeout=7):
    url = "https://www.so.com/s?q=" + urllib.parse.quote(query)
    page = _fetch(url, timeout)
    starts = [m.start() for m in re.finditer(r'<li class="res-list', page)]
    candidates, seen = [], set()
    for i, start in enumerate(starts):
        block = page[start: starts[i + 1] if i + 1 < len(starts) else start + 6000]
        m = re.search(
            r'<h3[^>]*class="res-title"[^>]*>\s*<a([^>]*)>(.*?)</a>', block, re.S,
        )
        if not m:
            continue
        attrs, title = m.group(1), _clean(m.group(2))
        mdurl = re.search(r'data-mdurl="([^"]+)"', attrs)
        href = re.search(r'href="([^"]+)"', attrs)
        link = html_lib.unescape((mdurl or href).group(1)) if (mdurl or href) else ""
        if not _passes(link, title):
            continue
        key = _domain(link) + title
        if key in seen:
            continue
        seen.add(key)
        sn = re.search(r'<p[^>]*class="res-desc"[^>]*>(.*?)</p>', block, re.S)
        if not sn:
            sn = re.search(r'<div[^>]*class="res-comm-con[^"]*"[^>]*>(.*?)</div>', block, re.S)
        if sn:
            snippet = _clean(sn.group(1))
        else:
            text = _clean(block)
            snippet = text.replace(title, "", 1).strip()[:180]
        candidates.append(_row(title, link, snippet))
    return _rank(candidates, limit)


class _CardParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cards = []
        self._in_card = False
        self._depth = 0
        self._skip = False
        self._meta = {}
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip = True
            return
        if tag == "div":
            if not self._in_card:
                a = dict(attrs)
                if "result-content" in (a.get("class") or "").split():
                    self._in_card = True
                    self._depth = 1
                    self._buf = []
                    meta = {}
                    raw = a.get("cr-params") or ""
                    if raw:
                        try:
                            meta = json.loads(raw)
                        except Exception:
                            meta = {}
                    self._meta = meta if isinstance(meta, dict) else {}
            else:
                self._depth += 1
                self._buf.append(" ")
        elif self._in_card and tag in ("p", "br", "li", "h3", "h4"):
            self._buf.append(" ")

    def handle_startendtag(self, tag, attrs):
        if self._in_card and tag in ("br", "img"):
            self._buf.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = False
            return
        if tag == "div" and self._in_card:
            self._depth -= 1
            if self._depth <= 0:
                text = _SPACE.sub(" ", "".join(self._buf)).strip()
                if text:
                    self.cards.append((self._meta, text))
                self._in_card = False
                self._buf = []

    def handle_data(self, data):
        if self._in_card and not self._skip:
            self._buf.append(data)


def _search_toutiao(query, limit=3, timeout=7):
    url = "https://so.toutiao.com/search?keyword=" + urllib.parse.quote(query)
    page = _fetch(url, timeout)
    parser = _CardParser()
    parser.feed(page)
    candidates, seen = [], set()
    for meta, text in parser.cards:
        if text.startswith(("大家都在搜", "当前结果为", "搜索智能聚合")):
            continue
        raw_url = meta.get("url") or ""
        target = ""
        if "h5_url=" in raw_url:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(raw_url).query)
            target = (qs.get("h5_url") or [""])[0]
        if not target:
            continue
        title = _clean(meta.get("title") or "") or _clean(text[:36])
        if not _passes(target, title):
            continue
        snippet = _clean(text)
        if title and snippet.startswith(title):
            snippet = snippet[len(title):].strip()
        snippet = snippet.lstrip("· ").strip()
        key = _domain(target) + title
        if key in seen:
            continue
        seen.add(key)
        candidates.append(_row(title, target, snippet))
    return _rank(candidates, limit)


_ENGINE_FUNCS = {
    "bing": _search_bing,
    "so": _search_so,
    "toutiao": _search_toutiao,
}


def search(query, limit=3, timeout=7, engine="bing"):
    global LAST_ERROR
    query = (query or "").strip()
    if not query:
        LAST_ERROR = "empty query"
        return []
    key = (engine, query, limit)
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < _CACHE_TTL:
        LAST_ERROR = ""
        return [dict(row) for row in cached[1]]
    func = _ENGINE_FUNCS.get(engine)
    if func is None:
        LAST_ERROR = "unknown engine: %s" % engine
        return []
    attempts = {"bing": 2, "toutiao": 3}.get(engine, 1)
    results = []
    for attempt in range(attempts):
        try:
            results = func(query, limit, timeout)
        except Exception as exc:
            LAST_ERROR = "%s: %s" % (type(exc).__name__, exc)
            results = []
        if results:
            break
        if attempt + 1 < attempts:
            time.sleep(0.4)
    if results:
        _CACHE[key] = (time.time(), [dict(row) for row in results])
        LAST_ERROR = ""
    elif not LAST_ERROR:
        LAST_ERROR = "no results"
    return results
