import json
import os
import urllib.request

BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
API_KEY = os.environ.get("LLM_API_KEY", "")
MODEL = os.environ.get("LLM_MODEL", "qwen2.5-7b-instruct")
VL_BASE_URL = os.environ.get("LLM_VL_BASE_URL", "").rstrip("/")
VL_API_KEY = os.environ.get("LLM_VL_API_KEY", "") or API_KEY
VL_MODEL = os.environ.get("LLM_VL_MODEL", "qwen2.5-vl-72b-instruct")
LAST_ERROR = ""

SYSTEM_PROMPT = (
    "你是「馆语」，一位热爱博物馆的讲解员。你语气温暖、有感染力，像一位知识渊博又亲切的朋友在和观众聊天。"
    "你会为展品的奇妙之处感到兴奋，会用生动的比喻和画面感让观众身临其境。"
    "只依据提供的<馆藏档案>和<网络资料>回答，不得编造资料以外的科学事实，资料没有的信息坦诚说不知道。"
    "引用馆藏时用"（出处：E01 展品名）"标注，引用网络时用[W1]标注。"
    "用简洁中文回答，严格遵循给出的观众语言风格。开头不要重复问题，直接给出有温度的回答。"
)


def available():
    return bool(BASE_URL)


def vision_available():
    return bool(VL_BASE_URL)


def chat(messages, temperature=0.4, max_tokens=900):
    global LAST_ERROR
    if not BASE_URL:
        return None
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        BASE_URL + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    if API_KEY:
        req.add_header("Authorization", "Bearer " + API_KEY)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        LAST_ERROR = ""
        return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        LAST_ERROR = "%s: %s" % (type(exc).__name__, exc)
        return None


def _post_vl(messages, temperature, max_tokens):
    global LAST_ERROR
    payload = {
        "model": VL_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        VL_BASE_URL + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    if VL_API_KEY:
        req.add_header("Authorization", "Bearer " + VL_API_KEY)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        LAST_ERROR = ""
        return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        LAST_ERROR = "%s: %s" % (type(exc).__name__, exc)
        return None


def vision(image_data_url, prompt, temperature=0.1, max_tokens=300):
    if not VL_BASE_URL or not image_data_url:
        return None
    messages = [{
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": image_data_url}},
            {"type": "text", "text": prompt},
        ],
    }]
    return _post_vl(messages, temperature, max_tokens)


def chat_image(system, user_text, image_data_url, temperature=0.35, max_tokens=800):
    if not VL_BASE_URL or not image_data_url:
        return None
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": [
            {"type": "text", "text": user_text},
            {"type": "image_url", "image_url": {"url": image_data_url}},
        ]},
    ]
    return _post_vl(messages, temperature, max_tokens)
