import argparse
import json
import re
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agents
import llm
import rag

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"

_IMAGE_DATA = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")


def parse_image(raw):
    if raw is None:
        return None, None
    if not isinstance(raw, dict):
        return None, "invalid image payload"
    data_url = raw.get("data_url") or ""
    if data_url:
        if not isinstance(data_url, str) or not _IMAGE_DATA.match(data_url) or len(data_url) > 3_000_000:
            return None, "invalid image data"
    features = raw.get("features")
    if features is not None and not isinstance(features, dict):
        return None, "invalid image features"
    if not data_url and not features:
        return None, None
    return {"data_url": data_url, "features": features}, None


def parse_history(raw):
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[-3:]:
        if not isinstance(item, dict):
            continue
        message = str(item.get("message") or "")[:200]
        answer = str(item.get("answer") or "")[:600]
        if message and answer:
            out.append({"message": message, "answer": answer})
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "Guanyu/0.1"

    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, (WEB / "index.html").read_text(encoding="utf-8"), "text/html; charset=utf-8")
        elif self.path == "/api/exhibits":
            self._send(200, {"exhibits": rag.EXHIBITS, "llm": llm.available(), "model": llm.MODEL})
        elif self.path == "/healthz":
            self._send(200, {"ok": True, "llm": llm.available(), "model": llm.MODEL})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/api/feedback":
            length = int(self.headers.get("Content-Length", "0"))
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except Exception:
                self._send(400, {"error": "invalid json"})
                return
            if not isinstance(payload, dict):
                self._send(400, {"error": "invalid payload"})
                return
            raw_cites = payload.get("citations") if isinstance(payload.get("citations"), list) else []
            cites = [str(c.get("id") if isinstance(c, dict) else c)[:16] for c in raw_cites[:6]]
            item = {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "rating": "up" if payload.get("rating") == "up" else "down",
                "question": str(payload.get("question") or "")[:200],
                "answer": str(payload.get("answer") or "")[:800],
                "intent": str(payload.get("intent") or "")[:16],
                "style": str(payload.get("style") or "")[:16],
                "citations": cites,
            }
            try:
                with open(ROOT / "data" / "feedback.jsonl", "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            except OSError:
                self._send(500, {"ok": False, "error": "feedback store unavailable"})
                return
            self._send(200, {"ok": True})
            return
        if self.path not in ("/api/chat", "/api/chat/stream"):
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            self._send(400, {"error": "invalid json"})
            return
        message = (payload.get("message") or "").strip()
        image, image_error = parse_image(payload.get("image"))
        if image_error:
            self._send(400, {"error": image_error})
            return
        if not message and not image:
            self._send(400, {"error": "message required"})
            return
        style = payload.get("style") or "auto"
        history = parse_history(payload.get("history"))

        if self.path == "/api/chat/stream":
            self._send_stream(message, style, image, history)
            return

        t0 = time.time()
        result = agents.orchestrate(message, style, image=image, history=history)
        result["elapsed_ms"] = int((time.time() - t0) * 1000)
        result["llm"] = llm.available()
        result["llm_error"] = llm.LAST_ERROR
        self._send(200, result)

    def _send_stream(self, message, style, image=None, history=None):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def write_event(event):
            line = "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            self.wfile.write(line.encode("utf-8"))
            self.wfile.flush()

        try:
            for event in agents.orchestrate_stream(message, style, image=image, history=history):
                write_event(event)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                write_event({"type": "error", "message": "%s: %s" % (type(exc).__name__, exc)})
            except Exception:
                pass


def main():
    parser = argparse.ArgumentParser(description="馆语 - 博物馆多智能体导览原型")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    browser_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = "http://%s:%d" % (browser_host, args.port)
    print("馆语原型已启动：%s" % url)
    print("模型后端：%s" % ("已连接 " + llm.MODEL if llm.available() else "离线规则模式（在 start.bat 里填 LLM_BASE_URL 可接入模型）"))
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()