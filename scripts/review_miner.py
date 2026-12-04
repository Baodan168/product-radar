#!/usr/bin/env python3
"""review_miner.py — 竞品差评挖掘线（选品第三信号源）。

拉竞品 1-3 星差评 → 本地规则聚类抱怨主题 → 输出 JSONL 供 LLM 精修。
产出 = "结构性抱怨"清单 → 反推改进型产品假设。

用法:
  python3 review_miner.py --asins B0GXJDCD1K,B0HDPBPCBY --marketplace UK
输出:
  /mnt/d/Desktop/定时推送/差评挖掘/差评挖掘_YYYY-MM-DD.json (全部数据+统计)
控制台打印抱怨主题 Top10。LLM 精修(逐条归因聚类)由 agent 会话按需执行。

⚠️ 额度: 卖家精灵 MCP 配额(2026-12-19 到期)。每 ASIN 1 次调用;
   服务端有缓存池(STALE=拉缓存), 但仍按调用计费。开跑前先看 quota_remaining。
"""
from __future__ import annotations
import argparse, json, sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".hermes" / "scripts"))
from sellersprite_mcp import call_tool  # noqa: E402

OUT_DIR = Path("/mnt/d/Desktop/定时推送/差评挖掘")

# 本地抱怨主题桶(英文差评高频词 → 主题)
BUCKETS = {
    "质量/易坏": ["broke", "broken", "fell apart", "cheap", "flimsy", "snapped", "ripped", "torn"],
    "尺寸偏差": ["too small", "too big", "size", "smaller than", "larger than", "doesn't fit", "did not fit"],
    "粘性/吸力弱": ["doesn't stick", "won't stick", "weak", "magnet", "adhesive", "suction"],
    "异味": ["smell", "smells", "odor", "stink"],
    "做工/毛刺": ["rough edges", "sharp", "burr", "poorly made", "poor quality"],
    "功能失效": ["stopped working", "doesn't work", "stopped", "broke after", "stopped holding"],
    "包装问题": ["packaging", "damaged box", "arrived damaged", "crushed"],
    "说明/安装": ["instructions", "hard to install", "difficult", "confusing", "no manual"],
    "发货/物流": ["arrived late", "delivery", "shipping", "missing part", "missing piece"],
}


def classify(text: str) -> list[str]:
    t = text.lower()
    return [topic for topic, kws in BUCKETS.items() if any(k in t for k in kws)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asins", required=True, help="逗号分隔 ASIN 列表")
    ap.add_argument("--marketplace", default="UK")
    ap.add_argument("--stars", default="1,2,3", help="挖掘的星级, 默认 1,2,3")
    args = ap.parse_args()
    asins = [a.strip().upper() for a in args.asins.split(",") if a.strip()]
    bad_stars = {int(s) for s in args.stars.split(",")}
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    results, all_bad = [], []
    for asin in asins:
        try:
            r = call_tool("asin_review_list", {"marketplace": args.marketplace, "asin": asin})
            payload = json.loads(r["result"]["content"][0]["text"])
        except Exception as e:
            print(f"⚠️ {asin} 拉取失败: {e}")
            continue
        reviews = payload.get("reviews", [])
        bad = [rv for rv in reviews if int(rv.get("star") or 0) in bad_stars]
        for rv in bad:
            rv["_topics"] = classify((rv.get("title") or "") + " " + (rv.get("content") or ""))
            rv["_asin"] = asin
        all_bad.extend(bad)
        results.append({
            "asin": asin, "total_returned": payload.get("returnedReviewCount"),
            "coverage": f"{payload.get('coverageStartDate')}~{payload.get('coverageEndDate')}",
            "collection_status": payload.get("collectionStatus"),
            "bad_review_count": len(bad),
        })
        print(f"  {asin}: 返回 {len(reviews)} 条, 差评 {len(bad)} 条")

    if not all_bad:
        print("无差评数据（星筛选过严或产品无差评）")
        return 0
    topic_cnt = Counter(t for rv in all_bad for t in rv["_topics"])
    star_cnt = Counter(rv.get("star") for rv in all_bad)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "marketplace": args.marketplace, "stars": sorted(bad_stars),
        "asins": results,
        "topic_stats": dict(topic_cnt.most_common()),
        "star_stats": dict(star_cnt),
        "reviews": all_bad,
    }
    out = OUT_DIR / f"差评挖掘_{datetime.now():%Y-%m-%d}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n✅ {out}")
    print(f"   差评 {len(all_bad)} 条 | 主题 Top: {topic_cnt.most_common(8)}")
    print("   → 下一步: 把该 JSON 喂给 agent 会话做 LLM 精修聚类(结构性抱怨→改进假设)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
