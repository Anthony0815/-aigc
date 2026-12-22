"""Offline regression checks for the demo, without credentials or external I/O."""
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from unittest.mock import patch

import agents
import app
import llm
import rag
import search


class OfflineRegression(unittest.TestCase):
    def setUp(self):
        # No actual LLM or public search requests should leave this process.
        for stub in (
            patch.object(llm, "BASE_URL", ""),
            patch.object(llm, "VL_BASE_URL", ""),
            patch.object(llm, "LAST_ERROR", ""),
            patch.object(search, "LAST_ERROR", "offline test"),
        ):
            stub.start()
            self.addCleanup(stub.stop)
        search_stub = patch.object(search, "search", return_value=[])
        self.web = search_stub.start()
        self.addCleanup(search_stub.stop)

    def test_all_existing_retrieval_examples(self):
        data = Path(__file__).resolve().parents[1] / "data" / "qa_eval.json"
        for row in json.loads(data.read_text(encoding="utf-8")):
            with self.subTest(question=row["question"]):
                response = agents.orchestrate(row["question"])
                self.assertEqual(response["intent"], "qa")
                self.assertEqual(response["citations"][0]["id"], row["expected"])

    def test_visitor_queries_never_use_exhibit_or_unverified_web(self):
        for text in (
            "今天闭馆吗？", "门票多少钱？", "附近哪里能停车？",
            "明天预约入馆需要带什么？", "博物馆怎么走？",
            "开放时间是几点？", "车位收费吗？", "逛完怎么预约？",
        ):
            with self.subTest(text=text):
                response = agents.orchestrate(text)
                self.assertEqual(response["intent"], "visitor")
                self.assertIn("无法核实", response["answer"])
                self.assertEqual(response["citations"], [])
                self.assertEqual(response["web_sources"], [])
                self.assertFalse(response["llm_used"])
        self.web.assert_not_called()

    def test_unknown_qa_and_creation_abstain(self):
        for text in ("你好", "世界首富是谁", "天气怎么样", "讲给孩子听"):
            with self.subTest(text=text):
                response = agents.orchestrate(text)
                self.assertIn("无法可靠回答", response["answer"])
                self.assertEqual(response["citations"], [])
                self.assertEqual(response["web_sources"], [])
        self.web.assert_not_called()
        self.assertEqual(rag.retrieve("xyzzy"), [])

    def test_normal_route_creation_and_qa(self):
        route = agents.orchestrate("带10岁孩子，只有25分钟")
        self.assertEqual(route["intent"], "route")
        self.assertIn("25 分钟", route["answer"])
        self.assertEqual(len(route["citations"]), 2)
        create = agents.orchestrate("带小学生看恐龙怎么讲？")
        self.assertEqual(create["intent"], "create")
        self.assertEqual(create["citations"][0]["id"], "E02")
        self.assertIn("小学", create["answer"])
        qa = agents.orchestrate("金刚石是在哪里形成的？")
        self.assertEqual(qa["intent"], "qa")
        self.assertEqual(qa["citations"][0]["id"], "E06")

    def test_image_query_can_use_identified_exhibit_without_text_match(self):
        # Deterministic visual features exercise the actual offline matcher.
        image = {"features": {
            "hue": [0, 0, 0, 0, 0, .1, .25, .45, .2, 0, 0, 0],
            "sat": .15, "light": .75, "edge": .15, "warm": .1,
        }}
        response = agents.orchestrate("请讲讲照片里的展品", image=image)
        self.assertIsNotNone(response["vision"])
        self.assertEqual(response["citations"][0]["id"], response["vision"]["exhibit_id"])

    def test_visitor_query_does_not_send_image_to_recognizer(self):
        with patch.object(agents, "_identify_image") as recognize:
            response = agents.orchestrate("今天闭馆吗？", image={"features": {}})
        recognize.assert_not_called()
        self.assertEqual(response["intent"], "visitor")

    def test_http_and_sse_entrypoints(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = "http://127.0.0.1:%d" % server.server_port
            with urlopen(base + "/healthz", timeout=5) as response:
                self.assertTrue(json.load(response)["ok"])
            with urlopen(base + "/", timeout=5) as response:
                html = response.read().decode("utf-8")
                self.assertIn("馆语", html)
                self.assertIn("参观须知", html)
            payload = json.dumps({"message": "门票多少钱？"}).encode()
            headers = {"Content-Type": "application/json"}
            with urlopen(Request(base + "/api/chat", payload, headers), timeout=5) as response:
                result = json.load(response)
                self.assertEqual(result["intent"], "visitor")
                self.assertIn("无法核实", result["answer"])
                self.assertFalse(result["citations"])
            with urlopen(Request(base + "/api/chat/stream", payload, headers), timeout=5) as response:
                events = [json.loads(line[6:]) for line in response.read().decode().splitlines()
                          if line.startswith("data: ")]
                self.assertEqual(events[-1]["type"], "final")
                self.assertEqual(events[-1]["intent"], "visitor")
                self.assertFalse(events[-1]["citations"])
                self.assertTrue(any(e.get("status") == "warn" for e in events))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
