import json
import re
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "exhibits.json"

with open(DATA_PATH, encoding="utf-8") as f:
    EXHIBITS = json.load(f)["exhibits"]

EX_BY_ID = {ex["id"]: ex for ex in EXHIBITS}

_CJK = re.compile(r"[\u4e00-\u9fff]+")
_LATIN = re.compile(r"[a-zA-Z0-9]+")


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


def score(query, ex):
    q = query.lower()
    s = 0.0
    if ex["name"] in q:
        s += 8.0
    for tag in ex["tags"]:
        if tag.lower() in q:
            s += 3.0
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
    return s


MIN_RELEVANCE = 2.0


def retrieve(query, k=3, min_score=0.0):
    """Rank candidates; never substitute an arbitrary exhibit for a zero hit."""
    ranked = sorted(((ex, score(query, ex)) for ex in EXHIBITS),
                    key=lambda hit: hit[1], reverse=True)
    return [(ex, round(s, 3)) for ex, s in ranked
            if s > 0 and s >= min_score][:max(0, k)]


if __name__ == "__main__":
    for q, _ in [("鲸鱼是鱼吗", "E01"), ("化石是怎么形成的", "E07")]:
        print(q, "->", [(e["id"], s) for e, s in retrieve(q, 3)])
