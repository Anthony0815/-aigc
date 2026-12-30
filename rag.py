import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "exhibits.json"

with open(DATA_PATH, encoding="utf-8") as f:
    _DATA = json.load(f)

META = _DATA.get("meta", {})
EXHIBITS = _DATA["exhibits"]

EX_BY_ID = {ex["id"]: ex for ex in EXHIBITS}

_CJK = re.compile(r"[\u4e00-\u9fff]+")
_LATIN = re.compile(r"[a-zA-Z0-9]+")

# 常见口语别名。它们只用于召回，不会改变馆藏档案里的正式名称。
ALIASES = {
    "老爷车": "别克牌箱式汽车",
    "别克": "别克牌箱式汽车",
    "皮影展": "雕光镂影",
    "钟表展": "时光圆舞曲",
    "古董钟": "时光圆舞曲",
    "刘长春皮箱": "刘长春",
    "奥运皮箱": "刘长春",
    "天德寺大钟": "天德寺铁钟",
    "大钟": "天德寺铁钟",
    "老车": "别克牌箱式汽车",
    "大炮": "哈奇开斯速射炮",
    "影子戏": "皮影",
    "近代大连展": "近代大连",
    "大连历史": "近代大连",
}


def _tokens(text):
    text = text.lower()
    toks = set()
    for seg in _CJK.findall(text):
        toks.update(seg)
        for i in range(len(seg) - 1):
            toks.add(seg[i:i + 2])
    toks.update(_LATIN.findall(text))
    return toks


def _doc_text(ex):
    return " ".join(
        [ex["name"], ex["hall"], " ".join(ex["tags"]), " ".join(ex["facts"]), ex.get("story", "")]
    )


_DOC_TOKENS = {ex["id"]: _tokens(_doc_text(ex)) for ex in EXHIBITS}


def normalize_query(query):
    """统一空白并加入口语别名，便于离线模式稳定召回。"""
    query = re.sub(r"\s+", " ", str(query or "")).strip().lower()
    additions = [formal for alias, formal in ALIASES.items() if alias in query]
    return (query + " " + " ".join(additions)).strip()


_NAME_PREFIX = re.compile(r"^(?:第[一二三四五六七八九十]+单元|馆藏珍品)[·・]")


def _bare_name(ex):
    return _NAME_PREFIX.sub("", ex["name"]).lower()


def score(query, ex):
    q = normalize_query(query)
    s = 0.0
    name = ex["name"].lower()
    if name in q:
        s += 12.0
    elif _bare_name(ex) in q:
        s += 11.0
    for tag in ex["tags"]:
        if tag.lower() in q:
            s += 4.0
    qt = _tokens(query)
    dt = _DOC_TOKENS[ex["id"]]
    if qt:
        bigrams = {t for t in qt if len(t) > 1}
        dbg = {t for t in dt if len(t) > 1}
        if bigrams:
            s += len(bigrams & dbg) / len(bigrams) * 6.0
        chars = {t for t in qt if len(t) == 1}
        dch = {t for t in dt if len(t) == 1}
        if chars:
            s += len(chars & dch) / len(chars) * 1.5
    # 让“展厅/楼层”这类泛词的得分低于具体展项名和标签。
    if ex["hall"].lower() in q:
        s += 1.0
    return round(s, 6)


def _active_on(ex, as_of=None):
    if not as_of:
        return True
    start = ex.get("start_date")
    end = ex.get("end_date")
    return (not start or as_of >= start) and (not end or as_of <= end)


def active_exhibits(as_of=None):
    """Return exhibits active on the requested ISO date (today by default)."""
    as_of = as_of or museum_today()
    return [ex for ex in EXHIBITS if _active_on(ex, as_of)]


def museum_today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def retrieve(query, k=3, as_of=None):
    query = str(query or "").strip()
    if not query:
        return []
    explicit = re.search(r"\bE(\d{2})\b", query.upper())
    ranked = sorted(active_exhibits(as_of), key=lambda ex: score(query, ex), reverse=True)
    if not ranked:
        return []
    if explicit:
        wanted = "E" + explicit.group(1)
        ranked.sort(key=lambda ex: ex["id"] != wanted)
        if ranked and ranked[0]["id"] == wanted:
            return [(ranked[0], 12.0)]
    hits = [(ex, round(score(query, ex), 3)) for ex in ranked[:max(1, int(k or 3))]]
    return hits if hits and hits[0][1] >= 2.0 else []


def explain(query, k=3):
    """给 API 和调试页使用的可解释检索结果。"""
    rows = []
    for ex, value in retrieve(query, k):
        q = normalize_query(query)
        matched_tags = [tag for tag in ex.get("tags", []) if tag.lower() in q]
        rows.append({
            "id": ex["id"],
            "name": ex["name"],
            "hall": ex["hall"],
            "score": value,
            "matched_tags": matched_tags[:6],
        })
    return rows


if __name__ == "__main__":
    for q, _ in [("旅顺大屠杀持续了几天", "E04"), ("刘长春的皮箱是谁捐赠的", "E10")]:
        print(q, "->", [(e["id"], s) for e, s in retrieve(q, 3)])
