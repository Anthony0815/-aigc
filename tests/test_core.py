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

    def test_zero_match_is_empty(self):
        self.assertEqual(rag.retrieve("火星移民攻略", 3), [])

    def test_date_filter_excludes_expired_exhibit(self):
        ex = dict(rag.EXHIBITS[0], start_date="2026-01-01", end_date="2026-12-31")
        old = rag.EXHIBITS
        rag.EXHIBITS = old + [ex]
        try:
            self.assertTrue(rag._active_on(ex, "2026-12-31"))
            self.assertFalse(rag._active_on(ex, "2027-01-01"))
        finally:
            rag.EXHIBITS = old

    def test_active_exhibits_filters_route_candidates(self):
        old = rag.EXHIBITS
        expired = dict(old[0], id="TEMP", name="临展测试", order=0,
                       start_date="2026-01-01", end_date="2026-12-31")
        rag.EXHIBITS = [expired] + old
        try:
            active = rag.active_exhibits("2027-01-01")
            self.assertNotIn("TEMP", {ex["id"] for ex in active})
            self.assertIn("E01", {ex["id"] for ex in active})
            selected, _ = agents._plan_route(
                {"minutes": 5, "interests": []}, as_of="2027-01-01"
            )
            self.assertNotIn("TEMP", {ex["id"] for ex in selected})
        finally:
            rag.EXHIBITS = old

    def test_default_retrieval_excludes_expired_exhibit(self):
        ex = dict(rag.EX_BY_ID["E13"], end_date="2026-12-31")
        with patch.object(rag, "EXHIBITS", [ex]), \
                patch.object(rag, "museum_today", return_value="2027-01-01"):
            self.assertEqual(rag.retrieve("E13", 1), [])
            self.assertEqual(agents._plan_route({"minutes": 30, "interests": []}), ([], 0))
        with patch.object(rag, "EXHIBITS", [ex]), \
                patch.object(rag, "museum_today", return_value="2026-12-31"):
            self.assertEqual(rag.retrieve("E13", 1)[0][0]["id"], "E13")

    def test_recognized_photo_survives_empty_text_retrieval(self):
        ex = rag.EX_BY_ID["E13"]
        vision = {"exhibit_id": ex["id"], "exhibit_name": ex["name"],
                  "confidence": 90, "reason": "测试", "mode_label": "测试"}
        with patch("agents._identify_image", return_value=vision), \
                patch("rag.retrieve", return_value=[]), \
                patch("agents.search.search", return_value=[]), \
                patch("agents.llm.available", return_value=False):
            result = agents.orchestrate("这是啥", "adult", image={"test": True})
        self.assertEqual(result["citations"][0]["id"], "E13")

    def test_create_with_empty_hits_does_not_crash(self):
        profile = agents.parse_profile("给小学生科普")
        with patch("rag.retrieve", return_value=[]):
            events = list(agents._create_flow("给小学生科普", profile, "child", "child"))
        self.assertEqual(events[-1]["citations"], [])
        self.assertIn("请告诉我", events[-1]["answer"])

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

    def test_colloquial_aliases_anchor_exhibits(self):
        self.assertEqual(agents._anchor_exhibit("那个大钟是干嘛的")["id"], "E11")
        self.assertEqual(agents._anchor_exhibit("老车是谁坐过的")["id"], "E13")
        self.assertEqual(agents._anchor_exhibit("皮影展在哪里")["id"], "E16")
        self.assertEqual(rag.retrieve("那个大钟是干嘛的", 1)[0][0]["id"], "E11")

    def test_info_and_guide_flows_never_dead_end(self):
        def run(msg, history=None):
            with patch("agents.search.search", return_value=[]), \
                    patch("agents.llm.available", return_value=False):
                return agents.orchestrate(msg, "auto", history=history)

        info = run("几点关门")
        self.assertEqual(info["evidence"], "馆方参观信息")
        self.assertIn("16:30", info["answer"])
        self.assertIn("16:00停止入内", info["answer"])
        self.assertNotIn("15:30", info["answer"])
        self.assertIn("实名免预约", info["answer"])
        self.assertEqual(info["citations"], [])
        self.assertFalse(info["web_used"])
        self.assertEqual(info["web_error"], "")

        hello = run("你好")
        self.assertEqual(hello["evidence"], "助手能力说明")
        self.assertEqual(hello["citations"], [])
        self.assertIn("馆语", hello["answer"])

        vague = run("这有啥好看的")
        self.assertEqual(vague["evidence"], "导览引导")
        self.assertEqual(vague["citations"], [])
        self.assertTrue(vague["followups"])

        offtopic = run("帮我写个数学作业")
        self.assertEqual(offtopic["evidence"], "馆藏外问题引导")
        self.assertEqual(offtopic["citations"], [])
        self.assertFalse(offtopic["web_used"])

        empty = run("火星移民攻略")
        self.assertEqual(empty["citations"], [])
        self.assertTrue(any(p in empty["answer"] for p in ("没有在当前馆藏档案中找到", "不在我的馆藏资料里")))

    def test_pronoun_question_uses_history(self):
        hist = [{"message": "皮影是啥玩意", "answer": "雕光镂影皮影展……"}]
        with patch("agents.search.search", return_value=[]), \
                patch("agents.llm.available", return_value=False):
            result = agents.orchestrate("那它呢", "auto", history=hist)
        self.assertEqual([c["id"] for c in result["citations"]], ["E16"])


if __name__ == "__main__":
    unittest.main()
