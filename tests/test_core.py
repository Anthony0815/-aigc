import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import agents
import rag
from unittest.mock import patch


class CoreTests(unittest.TestCase):
    def test_catalog_is_complete_and_ordered(self):
        self.assertEqual(len(rag.EXHIBITS), 18)
        self.assertEqual([e["order"] for e in rag.EXHIBITS], list(range(1, 19)))
        self.assertEqual(len(rag.EX_BY_ID), len(rag.EXHIBITS))

    def test_alias_retrieval(self):
        self.assertEqual(rag.retrieve("老爷车", 1)[0][0]["id"], "E13")
        self.assertEqual(rag.retrieve("皮影展", 1)[0][0]["id"], "E16")
        self.assertEqual(rag.retrieve("E17", 1)[0][0]["id"], "E17")

    def test_profile_and_intent(self):
        p = agents.parse_profile("带小学生参观 45 分钟")
        self.assertEqual(p["age"], "小学")
        self.assertEqual(p["minutes"], 45)
        self.assertEqual(agents.detect_intent("90分钟怎么逛"), "route")
        self.assertEqual(agents.detect_intent("把皮影讲给孩子听"), "create")

    def test_offline_orchestration(self):
        with patch("agents.search.search", return_value=[]):
            result = agents.orchestrate("刘长春的皮箱是谁捐赠的？", "adult")
        self.assertEqual(result["intent"], "qa")
        self.assertIn("E10", {c["id"] for c in result["citations"]})
        self.assertTrue(result["answer"])

    def test_web_queries_use_clean_topic(self):
        ex4 = rag.EX_BY_ID["E04"]
        msg = "旅顺大屠杀持续了几天？"
        must = agents._core_term(msg, ex4)
        self.assertEqual(must, "旅顺大屠杀")
        self.assertEqual(agents._web_queries(msg, ex4, must=must)[0], "旅顺大屠杀")
        ex10 = rag.EX_BY_ID["E10"]
        self.assertEqual(agents._core_term("带小学生看刘长春的皮箱怎么讲", ex10), "刘长春")

    def test_core_term_uses_curated_tag_and_full_name_query(self):
        ex13 = rag.EX_BY_ID["E13"]
        msg = "别克牌箱式汽车是谁坐过的？"
        must = agents._core_term(msg, ex13)
        self.assertEqual(must, "箱式汽车")
        self.assertEqual(agents._web_queries(msg, ex13, must=must)[0], "别克牌箱式汽车")
        ex5 = rag.EX_BY_ID["E05"]
        self.assertEqual(agents._core_term("俄国租借旅大是怎么回事？", ex5), "俄国租借")
        self.assertIn("大连博物馆", agents._web_queries("俄国租借旅大是怎么回事？", ex5, must="俄国租借")[1])

    def test_retrieval_matches_unit_name_without_prefix(self):
        self.assertEqual(rag.retrieve("旅大的开发与海防建设有哪些内容？", 1)[0][0]["id"], "E03")

    def test_web_stage_falls_back_to_other_engines(self):
        ex = rag.EX_BY_ID["E13"]
        msg = "别克牌箱式汽车是谁坐过的？"
        must = agents._core_term(msg, ex)
        ctx = agents._web_context_terms(ex, must)
        calls = []

        def fake_search(query, limit=3, timeout=7, engine="bing"):
            calls.append(engine)
            if engine == "bing":
                return [{
                    "title": "别克汽车官网", "url": "https://www.buick.com.cn/a",
                    "domain": "buick.com.cn", "snippet": "别克汽车报价",
                }]
            return [{
                "title": "参观大连博物馆", "url": "https://www.meipian.cn/x",
                "domain": "meipian.cn", "snippet": "别克牌箱式汽车,1927年日本殖民当局为在大连举办工业展览会",
            }]

        with patch("agents.search.search", side_effect=fake_search):
            gen = agents._web_stage(
                agents._web_queries(msg, ex, must=must), must=must, context=ctx,
            )
            stages = []
            try:
                while True:
                    stages.append(next(gen))
            except StopIteration as exc:
                rows = exc.value
        self.assertEqual([r["domain"] for r in rows], ["meipian.cn"])
        self.assertIn("so", calls)
        self.assertEqual(stages[-1]["status"], "done")


if __name__ == "__main__":
    unittest.main()
