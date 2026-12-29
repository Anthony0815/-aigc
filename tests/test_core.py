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


if __name__ == "__main__":
    unittest.main()
