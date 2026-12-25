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


def retrieve(query, k=3):
    ranked = sorted(EXHIBITS, key=lambda ex: score(query, ex), reverse=True)
    hits = [(ex, round(score(query, ex), 3)) for ex in ranked[:k]]
    return hits if hits and hits[0][1] > 0 else [(ranked[0], 0.0)]


if __name__ == "__main__":
    for q, _ in [("旅顺大屠杀持续了几天", "E04"), ("刘长春的皮箱是谁捐赠的", "E10")]:
        print(q, "->", [(e["id"], s) for e, s in retrieve(q, 3)])