import json
import time
from pathlib import Path

import rag

ITEMS = json.loads((Path(__file__).resolve().parent / "data" / "qa_eval.json").read_text(encoding="utf-8"))

hit1 = hit3 = 0
mrr = 0.0
latencies = []
rows = []
for item in ITEMS:
    t0 = time.perf_counter()
    hits = rag.retrieve(item["question"], 3)
    latencies.append((time.perf_counter() - t0) * 1000)
    ids = [ex["id"] for ex, _ in hits]
    ok1 = bool(ids) and ids[0] == item["expected"]
    ok3 = item["expected"] in ids
    hit1 += ok1
    hit3 += ok3
    if ok3:
        mrr += 1.0 / (ids.index(item["expected"]) + 1)
    rows.append((item["question"], item["expected"], ids[0] if ids else "-", "OK" if ok1 else "MISS"))

for q, exp, top, mark in rows:
    print("%-22s 期望 %-4s 命中 %-4s %s" % (q, exp, top, mark))

n = len(ITEMS)
print("-" * 46)
print("题量 %d ｜ Hit@1 %.1f%% ｜ Hit@3 %.1f%% ｜ MRR %.3f ｜ 平均检索 %.2f ms" % (
    n, hit1 / n * 100, hit3 / n * 100, mrr / n, sum(latencies) / n,
))
