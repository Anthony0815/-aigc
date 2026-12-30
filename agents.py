import json
import math
import re
import time

import llm
import rag
import search

AGE_RULES = [
    ("小学", ["小学", "孩子", "小朋友", "儿童", "亲子", "娃娃", "小孩"]),
    ("初中", ["初中", "中学生", "初一", "初二", "初三"]),
    ("高中", ["高中", "高中生"]),
    ("成人", ["成人", "家长", "深度"]),
]

INTEREST_KEYS = [
    "甲午", "旅顺", "海防", "军港", "达里尼", "大连港", "满铁", "日俄",
    "中山广场", "皮影", "钟表", "刘长春", "奥运", "铁钟", "水雷", "汽车",
    "别克", "焦裕禄", "金刚石", "绣品", "工业", "老街", "解放", "文化",
    "圆梦", "航母", "历史",
]

CREATE_MARKERS = ["讲给", "怎么讲", "科普", "研学", "任务单", "分龄"]
ROUTE_MARKERS = ["路线", "怎么逛", "参观顺序", "导览", "规划", "行程", "安排", "逛", "多久", "分钟", "小时"]

MUSEUM_SEARCH_NAME = "大连博物馆"

INTENT_LABELS = {"qa": "知识问答", "route": "导览编排", "create": "科普创作"}
STYLE_LABELS = {"auto": "自动", "child": "儿童", "teen": "青少年", "adult": "成人"}
STYLE_BY_AGE = {"小学": "child", "初中": "teen", "高中": "teen", "成人": "adult"}
STYLE_PROMPTS = {
    "child": (
        "观众语言风格：面向 6-12 岁儿童。你像一个会讲故事的大哥哥/大姐姐，语气活泼、有惊喜感。"
        "多用“你猜怎么着”“想象一下”“是不是超酷”这类互动口吻；"
        "用生活化比喻把知识变成画面，比如把皮影戏比作会动的影子小人。"
        "一次只讲一个知识点，讲完可以留一个小问题激发好奇心。"
    ),
    "teen": (
        "观众语言风格：面向 12-18 岁青少年。你像一个学识丰富但很酷的朋友，语气平等、有共鸣。"
        "先给一个让人“哇”的结论，再解释为什么；可以用“其实”“说白了”“有意思的是”过渡。"
        "少量术语顺手解释，偶尔联系生活或流行文化让知识更接地气。"
    ),
    "adult": (
        "观众语言风格：面向成人观众。你像一位资深策展人在和朋友喝茶聊天，语气从容、有见地。"
        "专业准确但不端着，可以分享一个让人会心一笑的细节或冷知识。"
        "结构清晰，适当延伸，让观众觉得“这趟没白来”。"
    ),
}


def parse_profile(message):
    age = "成人"
    for group, keywords in AGE_RULES:
        if any(k in message for k in keywords):
            age = group
            break
    minutes = None
    m = re.search(r"(\d+(?:\.\d+)?)\s*分钟", message)
    if m:
        minutes = int(float(m.group(1)))
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*个?小时", message)
        if m:
            minutes = int(float(m.group(1)) * 60)
    interests = [k for k in INTEREST_KEYS if k in message]
    return {"age": age, "minutes": minutes or 90, "interests": interests}


def detect_intent(message):
    if any(k in message for k in CREATE_MARKERS):
        return "create"
    if any(k in message for k in ROUTE_MARKERS):
        return "route"
    return "qa"


def _resolve_style(style, profile):
    if style not in STYLE_LABELS:
        style = "auto"
    effective = STYLE_BY_AGE.get(profile["age"], "adult") if style == "auto" else style
    return style, effective


def _stage(key, label, status, detail="", items=None):
    ev = {"type": "stage", "key": key, "label": label, "status": status, "detail": detail}
    if items:
        ev["items"] = [str(i)[:120] for i in items[:4]]
    return ev


def _final(intent, answer, citations, web, profile, llm_used, effective, web_error="", vision=None,
           evidence=None, followups=None):
    return {
        "type": "final",
        "intent": intent,
        "answer": answer,
        "citations": citations,
        "web_sources": web,
        "profile": profile,
        "llm_used": llm_used,
        "web_used": bool(web),
        "web_error": web_error,
        "effective_style": effective,
        "vision": vision,
        "evidence": evidence or ("识图辅助 · 馆藏+联网" if vision and web else (
            "识图辅助 · 馆藏" if vision else ("馆藏+联网" if web else "馆藏档案")
        )),
        "data_note": rag.META.get("note", ""),
        "followups": followups if followups is not None else _followups(intent, citations),
    }


def _citations(exhibits):
    return [{"id": ex["id"], "name": ex["name"]} for ex in exhibits]


def _followups(intent, citations):
    ids = [c.get("id") for c in citations if c.get("id")]
    ex = rag.EX_BY_ID.get(ids[0]) if ids else None
    tips = []
    if intent == "route":
        tips = ["带小学生怎么逛？", "近代大连展厅有哪七个单元？", "雕光镂影皮影展在哪里？"]
    elif intent == "create":
        if ex:
            tips.append("把「%s」讲给成人听" % ex["name"])
        tips += ["「时光圆舞曲」钟表展有什么看点？", "刘长春的皮箱是怎么一回事？"]
    else:
        if ex:
            order = ex.get("order", 0)
            nxt = next((e for e in rag.EXHIBITS if e.get("order") == order + 1), None)
            if nxt:
                tips.append("「%s」讲一讲" % nxt["name"])
        tips += ["90分钟怎么逛？", "带小学生看刘长春的皮箱怎么讲？"]
    return tips[:3]


_NOISE = (
    "为什么", "怎么样", "怎么讲", "怎么", "如何", "什么", "哪些", "是否",
    "可以", "请问", "介绍一下", "介绍", "讲给", "科普", "一下",
    "小学生", "中学生", "高中生", "小朋友", "孩子", "儿童", "家长", "观众",
    "讲解", "讲讲", "带", "看",
    "吗", "呢", "呀", "吧", "是", "的", "了", "会", "能",
)
_PUNCT = re.compile(r"[^\u4e00-\u9fffa-zA-Z0-9]+")


def _terms(message):
    text = message
    for word in _NOISE:
        text = text.replace(word, " ")
    text = _PUNCT.sub(" ", text)
    terms = []
    for part in text.split():
        if len(part) >= 2 and part not in terms:
            terms.append(part)
    return terms


def _web_query(message, ex):
    q = rag.normalize_query(message)
    tags = ex.get("tags", [])
    matched = [t for t in tags if t.lower() in q]
    rest = [t for t in tags if t not in matched and len(t) >= 2]
    terms = [
        t for t in _terms(q)
        if t in matched or not any(t != m and m.lower() in t.lower() for m in matched)
    ]
    parts = []
    for t in matched + terms + [ex["name"]] + rest:
        if t not in parts:
            parts.append(t)
    return " ".join(parts[:6]) or q


_NAME_SPLIT = re.compile(r"[·・—\-与及]")
_NAME_PREFIX = re.compile(r"^(?:第[一二三四五六七八九十]+单元|馆藏珍品)$")


def _name_terms(ex):
    name = ex.get("name", "")
    parts = [p.strip() for p in _NAME_SPLIT.split(name)]
    parts = [p for p in parts if len(p) >= 2 and not _NAME_PREFIX.match(p)]
    return parts


def _matched_terms(message, ex):
    q = rag.normalize_query(message)
    terms = []
    for t in _name_terms(ex) + [ex.get("name", "")] + ex.get("tags", []):
        t = (t or "").strip()
        if len(t) >= 2 and t.lower() in q and t not in terms:
            terms.append(t)
    return sorted(terms, key=len, reverse=True)


def _core_term(message, ex):
    q = rag.normalize_query(message)
    tags = [t for t in ex.get("tags", []) if t and t.lower() in q]
    if tags:
        return max(tags, key=len)
    hits = [k for k in INTEREST_KEYS if k.lower() in q]
    if hits:
        return max(hits, key=len)
    matched = _matched_terms(q, ex)
    if matched:
        return matched[0]
    return ""


def _topic_term(message, ex, must=""):
    matched = _matched_terms(message, ex)
    if matched:
        return matched[0]
    return must or ""


def _exhibit_name_query(ex):
    name = ex.get("name", "")
    name = re.sub(r"^(?:第[一二三四五六七八九十]+单元|馆藏珍品)[·・]", "", name)
    return name.replace("·", " ").replace("・", " ").strip()


def _web_context_terms(ex, must):
    if not must:
        return []
    terms = []
    for t in _name_terms(ex) + ex.get("tags", []):
        t = (t or "").strip()
        if len(t) < 2 or t == must or t in must or must in t:
            continue
        if t not in terms:
            terms.append(t)
    for t in (MUSEUM_SEARCH_NAME, "大连现代博物馆", "旅顺", "大连"):
        if t in must or must in t:
            continue
        if t not in terms:
            terms.append(t)
    return terms


def _vision_topic(ex):
    tags = ex.get("tags", [])
    specific = [t for t in tags if t not in _GENERIC_TAGS and len(t) >= 2]
    return specific[0] if specific else ex["name"]


_GENERIC_TAGS = {
    "博物馆", "文物", "陈列", "展览", "历史", "文化", "馆藏", "主题",
}


def _web_queries(message, ex, intent="qa", vision=False, must=""):
    q = rag.normalize_query(message)
    tags = ex.get("tags", [])
    matched = [t for t in tags if t.lower() in q]
    specific = [t for t in matched if t not in _GENERIC_TAGS]
    name_q = _exhibit_name_query(ex)
    if vision:
        topic = _vision_topic(ex)
        hint = "科普 讲解" if intent == "create" else "科普"
        general = " ".join(([topic] + [t for t in tags if t != topic][:3])[:5])
    else:
        topic = _topic_term(q, ex, must)
        if not topic:
            topic = specific[0] if specific else (matched[0] if matched else ex["name"])
        if intent == "create":
            hint = "科普 讲解"
        elif any(k in q for k in ("为什么", "原因")):
            hint = "原因"
        elif "是什么" in q or "什么是" in q:
            hint = "是什么"
        elif "怎么" in q:
            hint = "原理"
        else:
            hint = "科普"
        general = _web_query(q, ex)
    queries = []
    for q in (
        topic,
        "%s %s" % (topic, MUSEUM_SEARCH_NAME),
        name_q,
        '"%s" %s' % (topic, hint),
        general,
    ):
        q = (q or "").strip()
        if q and q not in queries:
            queries.append(q)
    return queries


def _web_stage(queries, limit=3, must=None, context=None, engines=None):
    if isinstance(queries, str):
        queries = [queries]
    queries = [q for q in queries if q]
    if must and must not in queries:
        queries.append(must)
    yield _stage(
        "web", "联网检索公开资料", "run",
        "正在 %d 路检索 · %s" % (len(queries), queries[0] if queries else "—"),
    )
    fetch_limit = limit + 4 if must else limit
    ctx = [c for c in (context or []) if c and c != must]
    strict, loose, seen = [], [], set()
    reordered = queries
    if len(queries) >= 3:
        reordered = [queries[1], queries[2], queries[0]] + queries[3:]
    caps = {"bing": 3, "so": 3, "toutiao": 2}
    for engine in (engines or search.ENGINES):
        if engine == "bing":
            plan = queries[:3]
        else:
            plan = reordered[:caps.get(engine, 3)]
        for query in plan:
            try:
                rows = search.search(query, limit=fetch_limit, engine=engine)
            except Exception:
                rows = []
            for row in rows:
                url = row.get("url", "")
                if not url or url in seen:
                    continue
                text = row.get("title", "") + row.get("snippet", "")
                if must and must not in text:
                    continue
                seen.add(url)
                if ctx and not any(c in text for c in ctx):
                    loose.append(row)
                else:
                    strict.append(row)
            if len(strict) >= limit:
                break
        if len(strict) >= limit:
            break
    results = (strict or loose)[:limit]
    if results:
        yield _stage(
            "web", "联网检索公开资料", "done",
            "%d 路检索 · %d 条网络资料已核对来源" % (len(queries), len(results)),
            ["%s · %s" % (r["domain"], r["title"]) for r in results],
        )
    else:
        if must:
            detail = "网络上暂无「%s」的可靠公开资料 · 已用馆藏档案回答" % must
        else:
            detail = "本次联网检索不可用 · 已用馆藏档案回答"
        yield _stage(
            "web", "联网检索公开资料", "warn", detail,
            ["网络异常或暂无相关结果"],
        )
    return results


HUE_NAMES = [
    "赤红", "橙金", "暖黄", "黄绿", "翠绿", "青绿",
    "湖青", "天青", "深蓝", "蓝紫", "紫红", "玫红",
]

_VISION_PROFILES = {
    "E01": {"hues": {2: .25, 1: .2, 7: .15, 8: .15, 0: .1, 3: .1}, "sat": (.05, .45), "light": (.35, .85), "edge": (.15, .8), "hint": "现代场馆 · 明亮大厅"},
    "E02": {"hues": {1: .25, 2: .2, 0: .15, 7: .15, 8: .1}, "sat": (.08, .5), "light": (.2, .7), "edge": (.2, .85), "hint": "展厅全景 · 暖色灯光"},
    "E03": {"hues": {8: .25, 7: .2, 6: .15, 1: .15, 2: .15}, "sat": (.06, .5), "light": (.2, .7), "edge": (.15, .85), "hint": "军港海防 · 蓝灰冷调"},
    "E04": {"hues": {8: .2, 1: .2, 0: .18, 7: .12, 2: .12}, "sat": (.1, .55), "light": (.08, .5), "edge": (.25, .95), "hint": "海战史料 · 沉暗色调"},
    "E05": {"hues": {1: .3, 2: .25, 0: .15, 3: .15}, "sat": (.05, .45), "light": (.3, .8), "edge": (.15, .8), "hint": "老地图档案 · 泛黄纸色"},
    "E06": {"hues": {1: .22, 2: .2, 0: .15, 8: .15, 7: .12}, "sat": (.02, .4), "light": (.1, .6), "edge": (.2, .9), "hint": "黑白老照片 · 铜铁暗调"},
    "E07": {"diversity": .7, "sat": (.15, .85), "light": (.25, .8), "edge": (.2, .9), "hint": "老街复原场景 · 多彩铺面"},
    "E08": {"hues": {0: .3, 1: .2, 2: .12, 8: .12, 3: .12}, "sat": (.1, .6), "light": (.15, .6), "edge": (.2, .9), "warm_min": .15, "hint": "抗争史料 · 暗红暖调"},
    "E09": {"hues": {0: .3, 1: .25, 2: .15, 3: .1}, "sat": (.15, .7), "light": (.25, .75), "edge": (.15, .85), "warm_min": .25, "hint": "解放主题 · 红色展墙"},
    "E10": {"hues": {1: .35, 2: .25, 0: .2, 3: .1}, "sat": (.08, .55), "light": (.12, .6), "edge": (.2, .85), "hint": "深褐牛皮皮箱 · 暖褐暗调"},
    "E11": {"hues": {1: .15, 2: .15, 0: .12, 8: .15, 7: .12, 9: .1}, "sat": (.02, .35), "light": (.08, .45), "edge": (.3, 1.0), "hint": "铁铸古钟 · 黑灰哑光"},
    "E12": {"hues": {8: .22, 1: .18, 0: .15, 2: .15, 9: .1}, "sat": (.03, .4), "light": (.1, .5), "edge": (.25, .9), "hint": "球形铁雷 · 暗色金属"},
    "E13": {"hues": {1: .18, 2: .15, 0: .15, 7: .15, 8: .15}, "sat": (.04, .45), "light": (.15, .65), "edge": (.2, .9), "hint": "黑色老爷车 · 镀铬反光"},
    "E14": {"hues": {2: .4, 1: .3, 3: .15, 0: .1}, "sat": (.08, .45), "light": (.45, .92), "edge": (.1, .7), "hint": "泛黄履历表 · 浅色纸页"},
    "E15": {"hues": {7: .2, 8: .2, 9: .15, 2: .15, 11: .15, 6: .1}, "sat": (.08, .55), "light": (.5, .98), "edge": (.1, .8), "hint": "璀璨金刚石 · 高明度反光"},
    "E16": {"diversity": .72, "sat": (.3, .95), "light": (.3, .9), "edge": (.2, 1.0), "warm_min": .12, "hint": "透光皮影 · 色彩浓艳"},
    "E17": {"hues": {1: .3, 2: .2, 0: .15, 4: .1, 8: .1}, "sat": (.1, .65), "light": (.1, .6), "edge": (.2, .95), "warm_min": .15, "hint": "鎏金钟表 · 暗调暖金"},
    "E18": {"diversity": .6, "sat": (.2, .9), "light": (.3, .85), "edge": (.15, .85), "hint": "原创展览 · 展板图文"},
}

MODE_LABELS = {"local": "本地色感匹配（离线）", "model": "视觉模型识别"}


def _clamp01(value, default=0.5):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return 0.0 if value < 0 else 1.0 if value > 1 else value


def _normalize_features(raw):
    if not isinstance(raw, dict):
        return None
    hue_raw = raw.get("hue")
    if not isinstance(hue_raw, list) or len(hue_raw) != 12:
        return None
    hue = [_clamp01(v, 0.0) for v in hue_raw]
    total = sum(hue)
    if total <= 0.05:
        return None
    return {
        "hue": [v / total for v in hue],
        "sat": _clamp01(raw.get("sat")),
        "light": _clamp01(raw.get("light")),
        "edge": _clamp01(raw.get("edge")),
        "warm": _clamp01(raw.get("warm")),
    }


def _range_fit(value, lo, hi):
    if lo <= value <= hi:
        return 1.0
    gap = (lo - value) if value < lo else (value - hi)
    return max(0.0, 1.0 - gap / max(hi - lo, .25))


def _entropy(hue):
    total = sum(hue) or 1.0
    ent = 0.0
    for p in hue:
        if p > 1e-6:
            ent -= (p / total) * math.log(p / total, 2)
    return ent / math.log(12, 2)


def _visual_scores(feats):
    ent = _entropy(feats["hue"])
    rows = []
    for ex in rag.EXHIBITS:
        prof = _VISION_PROFILES.get(ex["id"])
        if not prof:
            continue
        score = 0.0
        hues = prof.get("hues") or {}
        if hues:
            score += 62.0 * sum(feats["hue"][i] * w for i, w in hues.items())
        target = prof.get("diversity")
        if target is not None:
            div_score = 18.0 * max(0.0, 1.0 - abs(ent - target) / .5)
            if feats["sat"] < .28:
                div_score *= max(0.0, (feats["sat"] - .10) / .18)
            score += div_score
        score += 20.0 * _range_fit(feats["sat"], *prof["sat"])
        score += 18.0 * _range_fit(feats["light"], *prof["light"])
        score += 12.0 * _range_fit(feats["edge"], *prof["edge"])
        warm_min = prof.get("warm_min")
        if warm_min:
            score += 10.0 * _range_fit(feats["warm"], warm_min, 1.0)
        rows.append((ex, score))
    rows.sort(key=lambda row: -row[1])
    return rows


def _hue_reason(feats):
    idx = max(range(12), key=lambda i: feats["hue"][i])
    parts = ["主色" + HUE_NAMES[idx]]
    if feats["sat"] >= .5:
        parts.append("高饱和")
    elif feats["sat"] <= .2:
        parts.append("低饱和")
    if feats["light"] >= .62:
        parts.append("画面偏亮")
    elif feats["light"] <= .32:
        parts.append("画面偏暗")
    if feats["warm"] >= .3:
        parts.append("暖调明显")
    return " · ".join(parts)


def _local_vision(feats):
    rows = _visual_scores(feats)[:3]
    if not rows:
        return None
    top_ex, top_score = rows[0]
    temp = max(3.0, top_score * .12)
    weights = [math.exp((score - top_score) / temp) for _, score in rows]
    total = sum(weights)
    conf = int(round(weights[0] / total * 100))
    alts = [
        {"id": ex["id"], "name": ex["name"], "score": int(round(w / total * 100))}
        for (ex, _), w in zip(rows, weights)
    ]
    return {
        "exhibit_id": top_ex["id"],
        "exhibit_name": top_ex["name"],
        "confidence": max(5, min(99, conf)),
        "mode": "local",
        "mode_label": MODE_LABELS["local"],
        "reason": _hue_reason(feats),
        "hint": _VISION_PROFILES[top_ex["id"]].get("hint", ""),
        "alternatives": alts,
    }


def _vision_prompt():
    names = "、".join("%s %s" % (ex["id"], ex["name"]) for ex in rag.EXHIBITS)
    return (
        "你是博物馆识展助手。这张照片由观众在馆内拍摄，请判断最可能对应哪一件馆藏展项："
        + names
        + "。只输出一个 JSON：{\"id\":\"E03\",\"confidence\":78,\"reason\":\"不超过30字\"}。"
        "若不确定，选最接近的一件，并用 confidence 表示把握（0-100）。"
    )


def _identify_image(image):
    image = image or {}
    feats = _normalize_features(image.get("features"))
    data_url = image.get("data_url") or ""
    if data_url and llm.vision_available():
        out = llm.vision(data_url, _vision_prompt())
        if out:
            match = re.search(r"\{[^{}]*\}", out, re.S)
            try:
                data = json.loads(match.group(0)) if match else {}
            except ValueError:
                data = {}
            ex = rag.EX_BY_ID.get(str(data.get("id", "")).upper())
            if ex:
                try:
                    raw_conf = float(data.get("confidence", 70))
                except (TypeError, ValueError):
                    raw_conf = 70.0
                conf = raw_conf / 100.0 if raw_conf > 1 else raw_conf
                conf = min(.99, max(.05, conf))
                alts = []
                if feats:
                    rows = _visual_scores(feats)
                    alts = [
                        {"id": row_ex["id"], "name": row_ex["name"],
                         "score": int(round(min(95, max(5, s * .8))))}
                        for row_ex, s in rows[1:3]
                    ]
                return {
                    "exhibit_id": ex["id"],
                    "exhibit_name": ex["name"],
                    "confidence": int(round(conf * 100)),
                    "mode": "model",
                    "mode_label": MODE_LABELS["model"],
                    "reason": str(data.get("reason") or "视觉模型判断")[:40],
                    "hint": _VISION_PROFILES.get(ex["id"], {}).get("hint", ""),
                    "alternatives": alts,
                }
    if feats:
        return _local_vision(feats)
    return None


def _vision_stage(image):
    yield _stage("vision", "识图定位展品", "run", "正在提取画面特征 · 匹配馆藏视觉档案")
    info = _identify_image(image)
    if not info:
        yield _stage(
            "vision", "识图定位展品", "warn",
            "未收到可用的图像特征 · 本次按文字问题讲解",
        )
        return None
    alts = "、".join(
        "%s %s %d%%" % (a["id"], a["name"], a["score"])
        for a in info.get("alternatives", [])[1:3]
    )
    items = [
        "画面线索 · " + info["reason"],
        "识别方式 · " + info["mode_label"],
    ]
    if info.get("hint"):
        items.append("展项特征 · " + info["hint"])
    if alts:
        items.append("备选 · " + alts)
    yield _stage(
        "vision", "识图定位展品", "done",
        "识图锁定 · %s %s · 匹配 %d%%" % (
            info["exhibit_id"], info["exhibit_name"], info["confidence"],
        ),
        items,
    )
    return info


def _profile_stage(profile, intent, style, effective):
    items = [
        "观众画像 · %s" % profile["age"],
        "兴趣线索 · %s" % ("、".join(profile["interests"]) if profile["interests"] else "未提及"),
        "语言风格 · %s（%s）" % (STYLE_LABELS[effective], "手动选择" if style != "auto" else "自动判断"),
    ]
    detail = "意图 · " + INTENT_LABELS[intent]
    if intent == "route":
        detail += " · 时长 %d 分钟" % profile["minutes"]
    return _stage("profile", "解析问题与观众画像", "done", detail, items)


def _web_context(web):
    return "\n".join(
        "[W%d] %s（%s）：%s" % (i, r["title"], r["domain"], r["snippet"])
        for i, r in enumerate(web, 1)
    )


def _local_context(hits):
    return "\n".join(
        "[%s] %s（%s）：%s" % (ex["id"], ex["name"], ex["hall"], "；".join(ex["facts"]))
        for ex, _ in hits
    )


def _fallback_qa(hits, web, effective):
    ex = hits[0][0]
    facts = ex["facts"]
    if effective == "child":
        body = "%s\n\n先记住这一点：%s" % (ex.get("story") or ex["name"], facts[0])
    elif effective == "teen":
        body = "%s\n\n%s" % (facts[0], facts[1] if len(facts) > 1 else facts[0])
    else:
        body = "\n".join("- " + f for f in facts[:3])
    text = "关于「%s」（%s）：\n%s\n\n（出处：%s %s）" % (
        ex["name"], ex["hall"], body, ex["id"], ex["name"],
    )
    if web:
        text += "\n\n网络参考：[W1] %s（%s）" % (web[0]["title"], web[0]["domain"])
    return text


def _answer_qa(message, hits, web, effective, vision=None, image=None, history=None):
    answer, used = None, False
    if llm.available():
        system = llm.SYSTEM_PROMPT + "\n" + STYLE_PROMPTS[effective]
        if web:
            system += (
                "\n本次提供了网络资料，引用时用[W1]标注；"
                "回答中至少标注一条与问题相关的网络资料。"
            )
        else:
            system += "\n本次没有网络资料，不要使用[W1]等网络引用标注。"
        if vision:
            system += (
                "\n观众附上了一张展品照片，<识图结果>只是系统推测，"
                "不得声称照片里一定是什么；讲解时先用“照片里这件很可能是……”引出。"
            )
        parts = ["<馆藏档案>\n%s\n</馆藏档案>" % _local_context(hits)]
        if web:
            parts.append("<网络资料>\n%s\n</网络资料>" % _web_context(web))
        if vision:
            parts.append(
                "<识图结果>\n照片最可能对应 %s %s（%s，匹配度 %d%%，仅供参考）。\n</识图结果>"
                % (vision["exhibit_id"], vision["exhibit_name"],
                   vision["mode_label"], vision["confidence"])
            )
        if history:
            lines = []
            for item in history[-3:]:
                lines.append("观众：%s" % str(item.get("message", ""))[:120])
                lines.append("馆语：%s" % str(item.get("answer", ""))[:220])
            parts.append("<前情>\n%s\n</前情>" % "\n".join(lines))
        parts.append("观众问题：%s" % message)
        if web:
            rule = (
                "优先采用馆藏档案，馆藏和网络资料冲突时以馆藏档案为准；"
                "网络资料与馆藏一致时在句末并列标注[W1]，"
                "网络资料含馆藏之外的补充信息时也请融入并标注[W1]。"
            )
        else:
            rule = "本次没有网络资料，只依据馆藏档案回答，不要出现[W1]。"
        if history:
            rule += "前情只用于理解指代，不得把前情当作馆藏事实。"
        parts.append("请先给出一句结论，再用 2-4 句解释。" + rule)
        user_text = "\n\n".join(parts)
        image_url = (image or {}).get("data_url") or ""
        if image_url and llm.vision_available():
            answer = llm.chat_image(
                system, user_text, image_url, temperature=0.35, max_tokens=800,
            )
        else:
            answer = llm.chat(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_text},
                ],
                temperature=0.35,
                max_tokens=800,
            )
        used = answer is not None
    if not answer:
        answer = _fallback_qa(hits, web, effective)
    return answer, used


def _qa_flow(message, profile, style, effective, forced_ex=None, vision=None, image=None, history=None,
             retrieval_message=None):
    yield _profile_stage(profile, "qa", style, effective)

    query = (retrieval_message or message).strip() or message
    hits = rag.retrieve(query, 3)
    strong = [h for h in hits if h[1] >= 2.0]
    hits = strong or hits[:1]
    if forced_ex:
        rest = [h for h in hits if h[0]["id"] != forced_ex["id"]][:2]
        hits = [(forced_ex, 9.9)] + rest
    if not hits:
        yield _stage("retrieve", "调取馆藏档案", "done", "没有找到相关展项")
        yield _final("qa", "我没有在当前馆藏档案中找到与这个问题直接相关的展项。你可以换个展品名称、关键词，或问我开放时间和参观路线。", [], [], profile, False, effective, "no relevant exhibits", vision)
        return
    if forced_ex:
        detail = "识图锁定 · %s %s" % (forced_ex["id"], forced_ex["name"])
    else:
        detail = "命中 %d 件相关馆藏" % len(hits)
    yield _stage(
        "retrieve", "调取馆藏档案", "done",
        detail,
        ["%s %s · 相关度 %.1f" % (ex["id"], ex["name"], sc) for ex, sc in hits],
    )

    must = _core_term(query, hits[0][0])
    if not must and vision:
        must = _vision_topic(hits[0][0])
    web = yield from _web_stage(
        _web_queries(query, hits[0][0], vision=bool(vision), must=must),
        must=must or None,
        context=_web_context_terms(hits[0][0], must),
    )
    web_error = "" if web else (search.LAST_ERROR or "no relevant results")

    yield _stage(
        "fuse", "证据融合与可信度核对", "done",
        "馆藏 %d 条 + 网络 %d 条" % (len(hits), len(web)),
        ["馆藏档案优先，网络资料仅作补充", "出处可回溯，冲突以馆藏为准"],
    )

    yield _stage(
        "compose", "组织讲解与出处标注", "run",
        "按「%s」风格生成，正在核对出处" % STYLE_LABELS[effective],
    )
    answer, used = _answer_qa(
        message, hits, web, effective,
        vision=vision, image=image, history=history,
    )

    yield _final(
        "qa", answer, _citations([ex for ex, _ in hits]), web,
        profile, used, effective, web_error, vision,
    )


_INFO_WORDS = (
    "开放时间", "几点", "闭馆", "开门", "门票", "票价", "预约", "地址",
    "怎么去", "怎么走", "在哪", "在哪里", "哪里", "位置", "停车", "电话",
    "官网", "参观须知", "收费", "免费吗", "多少钱", "周一",
)

_SMALLTALK_WORDS = (
    "你好", "您好", "哈喽", "嗨", "hello", "在吗", "你是谁", "你叫什么",
    "你能干", "你会什么", "你能做什么", "你可以做什么", "怎么用",
    "自我介绍", "谢谢", "感谢", "再见", "拜拜", "辛苦了", "你真棒", "好的",
)

_VAGUE_WORDS = (
    "好看", "好玩", "看点", "推荐", "看什么", "有啥", "有什么", "值得", "亮点",
    "特色", "必看", "馆里", "馆内", "博物馆", "孩子", "小孩", "小朋友",
    "怎么逛", "介绍", "讲讲", "讲一讲", "说说", "看看", "讲",
)

_OFFTOPIC_WORDS = (
    "天气", "作业", "作文", "好吃", "美食", "餐厅", "吃饭", "外卖", "酒店",
    "游戏", "电影", "动画", "股票", "彩票", "翻译", "代码", "编程", "手机",
    "电脑", "写一首", "作诗", "唱歌", "星座", "生肖", "笑话",
)

_PRONOUN_MARKERS = (
    "它", "这个", "那个", "这件", "那件", "这台", "那台", "这座", "那座",
    "那辆", "那条", "这里", "那里", "上面", "刚才", "前面", "还有", "然后", "呢",
)

_GUIDE_EVIDENCE = {
    "vague": "导览引导",
    "offtopic": "馆藏外问题引导",
    "smalltalk": "助手能力说明",
}

_GUIDE_FOLLOWUPS = {
    "vague": ["「时光圆舞曲」钟表展有什么看点？", "90分钟怎么逛？", "带小学生看刘长春的皮箱怎么讲？"],
    "offtopic": ["近代大连基本陈列有哪七个单元？", "刘长春的皮箱是怎么一回事？", "大连博物馆开放时间是几点？"],
    "smalltalk": ["「时光圆舞曲」钟表展有什么看点？", "90分钟怎么逛？", "俄国的水雷长啥样？"],
}

_GUIDE_SYSTEM = (
    "你是大连博物馆的 AI 讲解员「馆语」。观众的问题可能口语化、很笼统，或者和展馆无关，"
    "你的任务是把对话引导回大连博物馆的参观与馆藏讲解，而不是让观众只得到一句“答不上来”。"
)
_GUIDE_RULES = {
    "vague": (
        "观众的问题比较笼统。不要编造具体馆藏细节；先用 2-3 句给出清晰方向："
        "按兴趣或年龄推荐 2-3 个馆内看点（只能使用<馆内速览>里的内容），"
        "最后用一个小问题帮观众缩小范围，比如问他想看哪一类或大概能逛多久。"
    ),
    "offtopic": (
        "这个问题与大连博物馆的馆藏和参观无关。先用一句话礼貌说明你只熟悉大连博物馆的展览，"
        "不要硬把问题扯到展品上，也不要编造馆藏外的事实；"
        "然后给出 2 个你确实能回答的馆内问题作为引导。"
    ),
    "smalltalk": (
        "这是寒暄或询问你的能力。友好简短地回应，用 2-3 句说明你能在大连博物馆帮观众做什么"
        "（讲展项、排参观路线、分龄科普、识图找展品），并给出 2 个可以直接问的例子。"
    ),
}


def _anchor_exhibit(message):
    q = rag.normalize_query(message)
    best, best_len = None, 0
    for ex in rag.EXHIBITS:
        tokens = [ex.get("name", "")] + _name_terms(ex) + [
            t for t in ex.get("tags", []) if len(t) >= 2 and t not in _GENERIC_TAGS
        ]
        for t in tokens:
            token = (t or "").strip().lower()
            if token and len(token) > best_len and token in q:
                best, best_len = ex, len(token)
    return best


def _is_info_question(message):
    return any(k in message for k in _INFO_WORDS)


def _is_smalltalk(message):
    text = message.strip().lower()
    return any(k in text for k in _SMALLTALK_WORDS)


def _is_vague(message):
    return any(k in message for k in _VAGUE_WORDS)


def _is_offtopic(message):
    return any(k in message for k in _OFFTOPIC_WORDS)


def _prev_question(history):
    for item in reversed(history or []):
        msg = str(item.get("message") or "").strip()
        if msg:
            return msg
    return ""


def _resolve_retrieval(message, history):
    prev = _prev_question(history)
    if prev and any(k in message for k in _PRONOUN_MARKERS):
        return prev + " " + message
    return message


def _info_answer(message, effective):
    meta = rag.META
    address = meta.get("address") or "大连市沙河口区会展路10号（星海湾广场西北侧）"
    hours = meta.get("open") or "10月1日至次年6月30日周二至周日 09:00—16:30，16:00停止入内；7月1日至8月31日 09:00—20:00，19:30停止入内；周一闭馆（法定节假日另行通知）"
    if effective == "child":
        head = "去大连博物馆之前，记住这几件事："
    elif effective == "teen":
        head = "大连博物馆参观信息，出发前看一眼："
    else:
        head = "大连博物馆参观信息："
    lines = [
        head,
        "- 地址：" + address,
        "- 开放时间：" + hours,
        "- 门票：普通观众持有效证件实名免预约；特殊/团体安排以馆方最新公告为准",
        "- 官网：www.dlmodernmuseum.com",
    ]
    text = "\n".join(lines)
    if any(k in message for k in ("停车", "讲解", "预约", "电话", "官网", "收费", "免费吗")):
        text += "\n- 停车、讲解预约等具体安排以馆方官网或公众号最新公告为准。"
    text += (
        "\n\n如果愿意告诉我大概能逛多久、和谁一起来，"
        "我可以接着帮你排一条参观路线，或者细讲你最感兴趣的展项。"
    )
    return text


def _guide_highlights():
    ids = ("E01", "E02", "E10", "E11", "E12", "E13", "E16", "E17")
    lines = []
    for i in ids:
        ex = rag.EX_BY_ID.get(i)
        if ex:
            lines.append("[%s] %s（%s）：%s" % (
                ex["id"], ex["name"], ex["hall"], "；".join(ex["facts"][:2]),
            ))
    meta = rag.META
    lines.append("参观信息：%s；%s；普通观众实名免预约；官网 www.dlmodernmuseum.com" % (
        meta.get("address", ""), meta.get("open", ""),
    ))
    return "\n".join(lines)


def _fallback_guide(message, mode, effective):
    if mode == "smalltalk":
        if any(k in message for k in ("谢谢", "感谢", "辛苦")):
            return (
                "不客气，很高兴能陪你逛大连博物馆。\n"
                "还想继续的话，可以问我：\n"
                "- 「时光圆舞曲」钟表展有什么看点？\n"
                "- 90分钟怎么逛？"
            )
        if any(k in message for k in ("再见", "拜拜")):
            return (
                "再见，欢迎下次再来大连博物馆。\n"
                "如果想让这趟参观更完整，可以回头看看《近代大连》基本陈列的七个单元。"
            )
        return (
            "你好，我是「馆语」，大连博物馆的讲解员。\n"
            "我可以陪你逛《近代大连》基本陈列的七个单元，讲讲天德寺铁钟、俄国海军水雷、"
            "别克牌箱式汽车、刘长春的奥运皮箱这些展项，也能按时间和同伴帮你排参观路线，"
            "或者把展品改写成孩子听得懂的故事。\n"
            "你可以直接问我：\n"
            "- 「时光圆舞曲」钟表展有什么看点？\n"
            "- 90分钟怎么逛？"
        )
    if mode == "offtopic":
        return (
            "这个问题不在我的馆藏资料里，我不能凭空编一个答案。\n"
            "我是大连博物馆的讲解员，更擅长带你从展柜里看这座城市的来路："
            "《近代大连》七个单元、天德寺铁钟、俄国海军水雷、刘长春的奥运皮箱，"
            "还有三楼的古董钟表展和四楼的皮影展。\n"
            "要不要换个问题试试：\n"
            "- 近代大连基本陈列有哪七个单元？\n"
            "- 刘长春的皮箱是怎么一回事？"
        )
    spots = [rag.EX_BY_ID[i] for i in ("E11", "E13", "E16") if i in rag.EX_BY_ID]
    lines = ["馆里值得看的地方不少，先给你三个方向："]
    for ex in spots:
        lines.append("- %s（%s）：%s" % (ex["name"], ex["hall"], ex["facts"][0]))
    lines.append("想看哪个？告诉我大概能逛多久、和谁一起来，我再帮你细讲或排路线。")
    return "\n".join(lines)


def _answer_guide(message, mode, effective, history=None):
    answer, used = None, False
    if llm.available():
        system = "\n".join((
            _GUIDE_SYSTEM,
            STYLE_PROMPTS[effective],
            _GUIDE_RULES.get(mode, _GUIDE_RULES["vague"]),
        ))
        parts = ["<馆内速览>\n%s\n</馆内速览>" % _guide_highlights()]
        if history:
            lines = []
            for item in history[-3:]:
                lines.append("观众：%s" % str(item.get("message", ""))[:120])
                lines.append("馆语：%s" % str(item.get("answer", ""))[:220])
            parts.append("<前情>\n%s\n</前情>" % "\n".join(lines))
        parts.append("观众问题：%s" % message)
        parts.append("请用 2-4 句话回应，不要使用[W1]等引用标注，只使用<馆内速览>里的事实。")
        answer = llm.chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": "\n\n".join(parts)},
            ],
            temperature=0.45,
            max_tokens=450,
        )
        used = answer is not None
    if not answer:
        answer = _fallback_guide(message, mode, effective)
    return answer, used


def _info_flow(message, profile, style, effective):
    yield _profile_stage(profile, "qa", style, effective)
    meta = rag.META
    yield _stage(
        "retrieve", "调取馆方参观信息", "done",
        "地址 · 开放时间 · 门票与官网",
        [meta.get("address", ""), meta.get("open", "")],
    )
    yield _stage(
        "compose", "整理参观信息并给出引导", "run",
        "按「%s」风格说明，并附继续参观建议" % STYLE_LABELS[effective],
    )
    answer = _info_answer(message, effective)
    yield _final(
        "qa", answer, [], [], profile, False, effective, "",
        evidence="馆方参观信息",
        followups=["90分钟怎么逛？", "带小学生怎么逛？", "「时光圆舞曲」钟表展有什么看点？"],
    )


def _guide_flow(message, profile, style, effective, mode="vague", history=None):
    yield _profile_stage(profile, "qa", style, effective)
    details = {
        "vague": "问题较笼统 · 先给参观方向，再追问缩小范围",
        "offtopic": "与大连博物馆馆藏无直接关联 · 礼貌说明并引导回馆内话题",
        "smalltalk": "寒暄或能力咨询 · 介绍「馆语」能做什么并给出提问示例",
    }
    yield _stage(
        "retrieve", "理解问题与馆藏匹配", "done",
        details.get(mode, details["vague"]),
        ["馆内看点 · 近代大连七个单元 / 铁钟 / 水雷 / 别克汽车 / 皮影 / 钟表"],
    )
    yield _stage(
        "compose", "组织引导与推荐追问", "run",
        "按「%s」风格生成引导，不做无依据回答" % STYLE_LABELS[effective],
    )
    answer, used = _answer_guide(message, mode, effective, history)
    yield _final(
        "qa", answer, [], [], profile, used, effective, "",
        evidence=_GUIDE_EVIDENCE.get(mode, "导览引导"),
        followups=_GUIDE_FOLLOWUPS.get(mode, _GUIDE_FOLLOWUPS["vague"]),
    )


def _fallback_create(ex, style, effective, web):
    f = ex["facts"]
    first, second = f[0], (f[1] if len(f) > 1 else f[0])
    third = f[2] if len(f) > 2 else second
    cite = "（出处：%s %s）" % (ex["id"], ex["name"])
    tasks = (
        "【研学任务单】\n"
        "1. 找到「%s」，记录它最让你好奇的一个特征。\n"
        "2. 用一句话向同伴解释：%s\n"
        "3. 画一张结构草图，标出 2 个关键部位。\n" % (ex["name"], first)
    )

    if style == "auto":
        text = (
            "【小学版】小朋友，%s 你可以先记住：%s\n\n"
            "【初中版】%s %s\n\n"
            "【成人版】%s 也可以结合展签延伸阅读：%s\n\n%s\n%s"
        ) % (
            ex["story"], first,
            first, second,
            second, third,
            tasks, cite,
        )
    else:
        label = STYLE_LABELS[effective]
        if effective == "child":
            body = "【%s版】%s 记住一句话：%s" % (label, ex["story"], first)
        elif effective == "teen":
            body = "【%s版】%s %s" % (label, first, second)
        else:
            body = "【%s版】%s %s" % (label, second, third)
        text = "%s\n\n%s\n%s" % (body, tasks, cite)

    if web:
        text += "\n\n网络参考：[W1] %s（%s）" % (web[0]["title"], web[0]["domain"])
    return text


def _answer_create(message, ex, web, style, effective, vision=None, image=None):
    answer, used = None, False
    if llm.available():
        system = llm.SYSTEM_PROMPT + "\n" + STYLE_PROMPTS[effective]
        if web:
            system += "\n本次提供了网络资料，引用时用[W1]标注。"
        else:
            system += "\n本次没有网络资料，不要使用[W1]等网络引用标注。"
        if vision:
            system += (
                "\n观众附上了展品照片，讲解对象由识图推测锁定。"
                "不得声称照片里一定是什么，需要时说明“照片里这件很可能是……”。"
            )
        parts = ["<馆藏档案>\n%s\n</馆藏档案>" % (
            "[%s] %s（%s）：%s；%s" % (
                ex["id"], ex["name"], ex["hall"], "；".join(ex["facts"]), ex.get("story", ""),
            )
        )]
        if web:
            parts.append("<网络资料>\n%s\n</网络资料>" % _web_context(web))
        if vision:
            parts.append(
                "<识图结果>\n照片最可能对应 %s %s（%s，匹配度 %d%%，仅供参考）。\n</识图结果>"
                % (vision["exhibit_id"], vision["exhibit_name"],
                   vision["mode_label"], vision["confidence"])
            )
        if style == "auto":
            parts.append((
                "请根据资料为「%s」起草讲解，严格输出四部分：\n"
                "【小学版】口语化、可用比喻，150字内；\n"
                "【初中版】解释原理，150字内；\n"
                "【成人版】延伸知识，120字内；\n"
                "【研学任务单】3条可执行任务。"
            ) % ex["name"])
        else:
            parts.append((
                "请根据资料为「%s」起草一段「%s」版讲解，120-180字，"
                "另附【研学任务单】3条可执行任务。"
            ) % (ex["name"], STYLE_LABELS[effective]))
        tail = "不得编造资料以外的科学事实；馆藏依据写作（出处：%s %s）。" % (
            ex["id"], ex["name"],
        )
        if web:
            tail += "网络资料与馆藏一致或作补充时均标注[W1]。"
        else:
            tail += "本次没有网络资料，不要出现[W1]。"
        parts.append(tail)
        user_text = "\n\n".join(parts)
        image_url = (image or {}).get("data_url") or ""
        if image_url and llm.vision_available():
            answer = llm.chat_image(
                system, user_text, image_url, temperature=0.55, max_tokens=1100,
            )
        else:
            answer = llm.chat(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_text},
                ],
                temperature=0.55,
                max_tokens=1100,
            )
        used = answer is not None
    if not answer:
        answer = _fallback_create(ex, style, effective, web)
    return answer, used


def _create_flow(message, profile, style, effective, forced_ex=None, vision=None, image=None,
                 retrieval_message=None):
    yield _profile_stage(profile, "create", style, effective)

    query = (retrieval_message or message).strip() or message
    hits = rag.retrieve(query, 1)
    if not forced_ex and not hits:
        yield _stage("retrieve", "锁定主题展项", "done", "没有找到相关展项")
        yield _final("create", "我没找到相关展项，请告诉我具体想讲解哪件展品。", [], [], profile, False, effective, "no relevant exhibits", vision)
        return
    ex = forced_ex or hits[0][0]
    yield _stage(
        "retrieve", "锁定主题展项", "done",
        "识图锁定讲解对象" if forced_ex else "已定位讲解对象",
        ["%s %s · %s" % (ex["id"], ex["name"], ex["hall"])],
    )

    must = _core_term(query, ex)
    if not must and vision:
        must = _vision_topic(ex)
    web = yield from _web_stage(
        _web_queries(query, ex, "create", vision=bool(vision), must=must),
        must=must or None,
        context=_web_context_terms(ex, must),
    )
    web_error = "" if web else (search.LAST_ERROR or "no relevant results")

    yield _stage(
        "fuse", "馆藏与网络素材融合", "done",
        "馆藏档案 + 网络 %d 条" % len(web),
        ["馆藏事实为骨架，网络资料作补充", "分龄改写，保留可回溯出处"],
    )

    target = "分龄四版讲解" if style == "auto" else "「%s」版讲解" % STYLE_LABELS[effective]
    yield _stage(
        "compose", "生成科普内容与研学任务", "run",
        "正在起草%s并核对出处" % target,
    )
    answer, used = _answer_create(
        message, ex, web, style, effective, vision=vision, image=image,
    )

    yield _final(
        "create", answer, _citations([ex]), web,
        profile, used, effective, web_error, vision,
    )


def _plan_route(profile, as_of=None):
    minutes = profile["minutes"]
    interests = profile["interests"]
    ordered = sorted(rag.active_exhibits(as_of), key=lambda ex: ex["order"])
    if interests:
        matched = [
            ex for ex in ordered
            if any(i in ex["tags"] or i in ex["name"] for i in interests)
        ]
        # 第一次来馆时保留场馆概览和基本陈列作为骨架，再插入兴趣展项。
        anchors = [ex for ex in ordered if ex["id"] in ("E01", "E02")]
        candidates = sorted({ex["id"]: ex for ex in anchors + matched}.values(), key=lambda ex: ex["order"]) or ordered
    else:
        candidates = ordered

    selected, used = [], 0
    for ex in candidates:
        if used + ex["visit_min"] <= minutes:
            selected.append(ex)
            used += ex["visit_min"]
    if not selected and candidates:
        selected = [candidates[0]]
        used = min(minutes, candidates[0]["visit_min"])
    return selected, used


def _route_text(profile, selected, used, web):
    minutes = profile["minutes"]
    lines = ["为你规划 %d 分钟参观路线（%d 站，约 %d 分钟）：" % (minutes, len(selected), used)]
    for idx, ex in enumerate(selected, 1):
        lines.append("%d. %s｜%s（约 %d 分钟）" % (idx, ex["hall"], ex["name"], ex["visit_min"]))
        lines.append("   看点：" + "；".join(ex["facts"][:2]))
    if minutes - used >= 10:
        lines.append("剩余约 %d 分钟，可在互动区自由体验。" % (minutes - used))
    if selected:
        floors = []
        for ex in selected:
            floor = ex["hall"].split("·", 1)[0]
            if floor not in floors:
                floors.append(floor)
        if len(floors) > 1:
            lines.append("动线提示：按楼层顺序参观，减少折返（%s）。" % " → ".join(floors))
    if web:
        lines.append("")
        lines.append("【网络参考 · 以馆方最新公告为准】")
        for i, r in enumerate(web, 1):
            tip = r["snippet"] or "详见来源页面"
            lines.append("[W%d] %s：%s（%s）" % (i, r["title"], tip[:80], r["domain"]))
    lines.append("（路线依据馆藏档案编排，开放信息以馆方最新公告为准）")
    return "\n".join(lines)


def _route_flow(profile, style, effective):
    yield _profile_stage(profile, "route", style, effective)

    selected, used = _plan_route(profile)
    yield _stage(
        "retrieve", "按兴趣与时长编排展项", "done",
        "%d 站 · 约 %d 分钟" % (len(selected), used),
        ["%d. %s" % (i, ex["name"]) for i, ex in enumerate(selected[:4], 1)],
    )

    web = yield from _web_stage(
        [MUSEUM_SEARCH_NAME], limit=2, must="大连博物馆",
    )
    web_error = "" if web else (search.LAST_ERROR or "no results")

    yield _stage(
        "fuse", "补充开放信息与网络参考", "done",
        "网络 %d 条 · 仅作参观提示" % len(web),
        ["路线数据来自馆藏档案", "开放信息以馆方公告为准"],
    )

    yield _stage(
        "compose", "生成路线单与出处标注", "done",
        "按「%s」风格整理讲解要点" % STYLE_LABELS[effective],
    )
    answer = _route_text(profile, selected, used, web)

    yield _final(
        "route", answer, _citations(selected), web,
        profile, False, effective, web_error,
    )


def orchestrate_stream(message, style="auto", image=None, history=None):
    message = (message or "").strip()
    if not message and image:
        message = "请讲讲照片里的展品"
    t0 = time.time()

    vision = None
    if image:
        vision = yield from _vision_stage(image)
    forced_ex = rag.EX_BY_ID.get(vision["exhibit_id"]) if vision else None

    profile = parse_profile(message)
    style, effective = _resolve_style(style, profile)
    profile["style"] = style
    profile["effective_style"] = effective
    intent = detect_intent(message)
    if vision and intent == "route":
        intent = "qa"

    own_anchor = _anchor_exhibit(message)
    retrieval_message = _resolve_retrieval(message, history)
    anchor = forced_ex or own_anchor or _anchor_exhibit(retrieval_message)
    info_ask = _is_info_question(message)

    if intent == "route":
        flow = _route_flow(profile, style, effective)
    elif intent == "create":
        if anchor:
            flow = _create_flow(
                message, profile, style, effective,
                forced_ex=forced_ex, vision=vision, image=image,
                retrieval_message=retrieval_message,
            )
        else:
            flow = _guide_flow(message, profile, style, effective, "vague", history=history)
    elif forced_ex:
        flow = _qa_flow(
            message, profile, style, effective,
            forced_ex=forced_ex, vision=vision, image=image, history=history,
        )
    elif info_ask and (own_anchor is None or own_anchor["id"] == "E01"):
        flow = _info_flow(message, profile, style, effective)
    elif anchor:
        flow = _qa_flow(
            message, profile, style, effective,
            vision=vision, image=image, history=history,
            retrieval_message=retrieval_message,
        )
    elif _is_smalltalk(message):
        flow = _guide_flow(message, profile, style, effective, "smalltalk", history=history)
    elif _is_offtopic(message):
        flow = _guide_flow(message, profile, style, effective, "offtopic", history=history)
    elif _is_vague(message):
        flow = _guide_flow(message, profile, style, effective, "vague", history=history)
    else:
        flow = _guide_flow(message, profile, style, effective, "offtopic", history=history)

    for ev in flow:
        if ev.get("type") == "final":
            ev["elapsed_ms"] = int((time.time() - t0) * 1000)
            ev["llm"] = llm.available()
            ev["llm_error"] = llm.LAST_ERROR
        yield ev


def orchestrate(message, style="auto", image=None, history=None):
    result = {}
    for ev in orchestrate_stream(message, style, image=image, history=history):
        if ev.get("type") == "final":
            result = dict(ev)
            result.pop("type", None)
    return result
