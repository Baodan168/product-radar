#!/usr/bin/env python3
"""keyword_validate.py [UK 副本，源=product-radar-de] — 趋势发现候选词的量化验证（P0，接卖家精灵 MCP）

背景：2026-12-05 趋势发现流程升级。原流程候选打分全靠 LLM 印象，
现对每个候选德语关键词调卖家精灵 DE 站数据做量化验证。

数据源（2026-12-05 实测口径）：
  keyword_aba_list   → ABA 搜索词：月搜索量(searches)/曝光/点击/购买/购买率/均价/集中度（主源）
  keyword_aba_trend  → ABA 历史走势（月度，头部候选才拉，避免烧额度）
  keyword_related_list → 词库未收录时用相关词扩展做旁证（备用）
  ⚠️ keyword_batch_info / keyword_trend 要求词在「月度统计词库」内，
     长尾候选词基本不收录（实测 Kugelschreiber 都 no_data），不作主源。

输出：stdout 紧凑判定表 + 落盘 data/keyword_validate/{日期}_validation.json
判定只是数据建议（PASS/WEAK/NO_DATA），最终取舍由发现 cron 的 LLM 综合判断。

用法:
    python3 keyword_validate.py "Küchenhelfer Silikon,Blumenfest Deko,..."
退出码: 0 正常；2 参数/额度问题
"""
import argparse
import json
import sys
import os
from datetime import datetime

sys.path.insert(0, os.path.expanduser("~/.hermes/scripts"))
from sellersprite_mcp import call_tool, parse_data  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "data", "keyword_validate")

# 阈值（UK 站轻小件品类经验值，可按实际调整）
MIN_SEARCHES_OK = 1000        # 月搜索量下限，低于此视为需求太窄
TOP_TREND_COUNT = 3           # 对头部候选拉 ABA 月度走势


def _err_payload(data):
    """API 会把业务错误放在 content JSON 的 error 字段，不算异常，需显式检查。"""
    return isinstance(data, dict) and data.get("error")


def aba_list(keyword):
    r = call_tool("keyword_aba_list", {"keyword": keyword, "marketplace": "UK"})
    return parse_data(r)


def aba_trend(keyword):
    r = call_tool("keyword_aba_trend", {
        "keyword": keyword, "marketplace": "UK",
        "granularity": "MONTH",
    })
    return parse_data(r)


def related_list(seed):
    r = call_tool("keyword_related_list", {"seedKeyword": seed, "marketplace": "UK"})
    return parse_data(r)


def validate_one(keyword):
    row = {"keyword": keyword, "source": None}
    # 主源：ABA
    try:
        d = aba_list(keyword)
        if _err_payload(d):
            row["aba_error"] = str(d.get("error"))[:120]
        else:
            items = d.get("items") or []
            # ABA 返回的是小写归一化词，取匹配项
            hit = next((it for it in items
                        if it.get("keyword", "").lower() == keyword.lower()), items[0] if items else None)
            if hit:
                row["source"] = "aba"
                row.update({
                    "searches": hit.get("searches"),
                    "impressions": hit.get("impressions"),
                    "clicks": hit.get("clicks"),
                    "purchases": hit.get("purchases"),
                    "purchaseRate": hit.get("purchaseRate"),
                    "avgPrice": hit.get("avgPrice"),
                    "searchRank": hit.get("searchRank"),
                    "searchRankGrowthRate": hit.get("searchRankGrowthRate"),
                    "top3Asins": [a.get("asin") for a in (hit.get("top3Asins") or [])],
                    "top3ClickShare": [a.get("clickShare") for a in (hit.get("top3Asins") or [])],
                })
    except Exception as e:
        row["aba_error"] = str(e)[:120]

    # 备用：相关词扩展（ABA 无收录时）
    if not row.get("searches"):
        try:
            d = related_list(keyword)
            if not _err_payload(d):
                items = d.get("items") or []
                if items:
                    row["source"] = "related"
                    row["relatedTop"] = [{
                        "kw": it.get("keyword"),
                        "searches": it.get("searches"),
                        "purchaseRate": it.get("purchaseRate"),
                    } for it in items[:3]]
        except Exception as e:
            row["related_error"] = str(e)[:120]

    # 判定建议
    sv = row.get("searches")
    if not sv:
        row["verdict"], row["note"] = "NO_DATA", "ABA 无收录，相关词扩展也无数据——需求太小或词太窄"
    elif sv < MIN_SEARCHES_OK:
        row["verdict"], row["note"] = "WEAK", f"月搜索{sv}，需求偏窄"
    else:
        note = f"月搜索{sv}"
        if row.get("avgPrice"):
            note += f"，均价£{row['avgPrice']:.2f}"
        top = row.get("top3ClickShare") or []
        if top:
            conc = sum(x or 0 for x in top)
            note += f"，Top3点击集中度{conc:.0%}"
        if row.get("purchaseRate"):
            note += f"，购买率{row['purchaseRate']:.2%}"
        gr = row.get("searchRankGrowthRate")
        if gr is not None:
            note += f"，排名环比{gr:+.1f}%"
        row["verdict"], row["note"] = "PASS", note
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("keywords", help="德语关键词，逗号分隔，建议≤8个")
    ap.add_argument("--save", default="1", help="是否落盘（默认1）")
    args = ap.parse_args()

    kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
    if not kws:
        print("❌ 无有效关键词")
        return 2
    if len(kws) > 10:
        print(f"⚠️ 超过10词，截断为前10: {kws[:10]}")
        kws = kws[:10]

    print(f"📊 验证 {len(kws)} 个候选词（UK 站 ABA 口径）...")
    rows = []
    for kw in kws:
        try:
            row = validate_one(kw)
        except Exception as e:
            row = {"keyword": kw, "verdict": "NO_DATA", "note": f"调用异常: {str(e)[:100]}"}
        rows.append(row)
        print(f"  [{row['verdict']:8s}] {kw}  {row.get('note','')}")

    # 头部候选拉 ABA 月度走势（趋势证据）
    ranked = sorted([r for r in rows if r.get("searches")],
                    key=lambda r: r.get("searches") or 0, reverse=True)[:TOP_TREND_COUNT]
    for r in ranked:
        try:
            t = aba_trend(r["keyword"])
            if not _err_payload(t):
                r["aba_trend"] = t
                print(f"  📈 走势: {r['keyword']} 已拉取")
        except Exception as e:
            r["trend_error"] = str(e)[:120]

    print("\n===== 判定表 =====")
    for r in rows:
        t = r.get("aba_trend") or {}
        trend_bit = " 有月度走势" if t else ""
        print(f"[{r['verdict']:8s}] {r['keyword']:42s} 来源:{r.get('source','-')} {r.get('note','')}{trend_bit}")

    n_pass = sum(1 for r in rows if r["verdict"] == "PASS")
    print(f"\n汇总: PASS {n_pass} / WEAK {sum(1 for r in rows if r['verdict']=='WEAK')} / NO_DATA {sum(1 for r in rows if r['verdict']=='NO_DATA')}")

    if args.save == "1":
        os.makedirs(OUT_DIR, exist_ok=True)
        out = {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "keywords": kws,
            "results": rows,
        }
        fn = os.path.join(OUT_DIR, f"{out['date']}_validation.json")
        with open(fn, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"✅ 已保存: {fn}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
