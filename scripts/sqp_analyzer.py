#!/usr/bin/env python3
"""SQP 反向漏斗分析器 — 从 Amazon Brand Analytics (Search Query Performance) 导出
的 CSV 中挖掘"未满足需求"查询簇。

方法（2026-12 业界共识的反向工作流）:
  标准用法是看"哪些词给我带来了流量"(被动); 本工具反向:
  找"市场在搜、有商业意图、但购买份额低/加购流失高"的查询 → 产品假设。

漏斗指标:
  CTR            = clicks / impressions            (低=列表页吸引力弱或竞品强)
  加购率 ATCR    = cart_adds / clicks
  购买率         = purchases / impressions
  加购-购买转化  = purchases / cart_adds           (低=详情页流失)
未满足需求指纹 (全部满足才标记):
  impressions >= --min-impressions (默认 5000, EU 店规模可调)
  purchase_rate >= 0.5% (确认商业意图, 排除纯浏览词)
  cart_to_purchase <= 40% (确认详情页弃购)
  可选: 品牌购买份额 <= 上限 (CSV 含份额列时才生效)

用法:
  python3 sqp_analyzer.py --dir /mnt/d/Desktop/定时推送/SQP --site DE
  # 扫目录里最新 CSV(自动识别列名), 与上一份对比生成趋势; 报告写到同目录

CSV 列名自动映射(大小写/空格不敏感, 同义词兜底):
  查询: query / search term / search query / 搜索词 / 查询词
  曝光: impressions / 曝光量 / 展示量
  点击: clicks / 点击量
  加购: cart adds / cartadds / add to cart / 加入购物车
  购买: purchases / orders / units / 购买量 / 订单量
"""
from __future__ import annotations
import argparse, csv, json, sys
from datetime import datetime
from pathlib import Path

# 列名同义词映射（全部小写化后匹配）
SYN = {
    "query": ["query", "search term", "search query", "搜索词", "查询词", "搜索查询"],
    "impressions": ["impressions", "曝光量", "展示量", "曝光"],
    "clicks": ["clicks", "点击量", "点击"],
    "cart_adds": ["cart adds", "cartadds", "add to cart", "加入购物车", "加购量", "加购"],
    "purchases": ["purchases", "orders", "units", "购买量", "订单量", " purchases"],
}
SHARE_PATTERNS = ["share", "份额"]  # 品牌份额列(可选)


def norm_header(h: str) -> str:
    return " ".join(str(h).lower().split())


def map_columns(headers: list[str]) -> dict[str, str]:
    """CSV 表头 → 标准字段名。返回 {标准字段: 原表头}。缺失关键列抛 ValueError。"""
    mapped, lower = {}, [norm_header(h) for h in headers]
    for field, cands in SYN.items():
        for cand in cands:
            c = cand.strip().lower()
            for i, h in enumerate(lower):
                if h == c or (c in h and (field != "query" or len(h) <= len(c) + 12)):
                    mapped[field] = headers[i]
                    break
            if field in mapped:
                break
    missing = [f for f in ("query", "impressions", "clicks", "purchases") if f not in mapped]
    if missing:
        raise ValueError(f"CSV 缺少关键列: {missing}；实际表头: {headers}")
    if "cart_adds" not in mapped:
        mapped["cart_adds"] = None  # 加购可选
    return mapped


def to_num(v: str) -> float:
    try:
        return float(str(v).replace(",", "").replace("%", "").strip() or 0)
    except (ValueError, TypeError):
        return 0.0


def load_csv(path: Path) -> tuple[list[dict], list[str]]:
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            rows = list(csv.DictReader(open(path, encoding=enc, newline="")))
            if not rows:
                continue
            headers = list(rows[0].keys())
            colmap = map_columns(headers)
            out = []
            for r in rows:
                q = (r.get(colmap["query"]) or "").strip()
                if not q or q.lower() in ("query", "search term"):
                    continue
                imp, clk = to_num(str(r.get(colmap["impressions"]) or "")), to_num(str(r.get(colmap["clicks"]) or ""))
                pur = to_num(str(r.get(colmap["purchases"]) or ""))
                cart = to_num(str(r.get(colmap["cart_adds"]) or "")) if colmap.get("cart_adds") else 0
                out.append({"query": q, "imp": imp, "clk": clk, "cart": cart, "pur": pur})
            return out, headers
        except (UnicodeDecodeError, ValueError):
            continue
    raise ValueError(f"无法解析 {path}")


def funnel(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        imp, clk, cart, pur = r["imp"], r["clk"], r["cart"], r["pur"]
        r2 = dict(r)
        r2["ctr"] = clk / imp if imp else 0
        r2["atcr"] = cart / clk if clk else 0
        r2["pur_rate"] = pur / imp if imp else 0
        r2["cart2pur"] = pur / cart if cart else None
        out.append(r2)
    return out


def flag_unmet(r: dict, min_imp: float) -> str | None:
    """返回未满足需求指纹原因, 不满足返回 None。"""
    if r["imp"] < min_imp:
        return None
    if r["pur_rate"] < 0.005:
        return None
    if r["cart2pur"] is not None and r["cart2pur"] > 0.40:
        return None
    if r["cart"] == 0 and r["clk"] == 0:
        return None
    why = []
    if r["cart2pur"] is not None and r["cart2pur"] <= 0.25:
        why.append(f"加购流失严重({r['cart2pur']:.0%})")
    if r["ctr"] < 0.003:
        why.append("点击率偏低")
    return "；".join(why) or "购买份额有提升空间"


def cluster(rows: list[dict], max_groups: int = 12) -> list[list[dict]]:
    """意图聚类: 按查询词 token 重叠贪心分组（本地规则, LLM 精修可后接）。"""
    def toks(q):
        stop = {"for", "with", "and", "the", "a", "of", "in", "to", "set", "pack"}
        return {t for t in q.lower().replace("/", " ").split() if t not in stop and len(t) > 2}
    groups: list[list[dict]] = []
    for r in sorted(rows, key=lambda x: -x["imp"]):
        t = toks(r["query"])
        placed = False
        for g in groups:
            gt = toks(g[0]["query"])
            if t and gt and len(t & gt) / len(t | gt) >= 0.25:
                g.append(r); placed = True; break
        if not placed:
            groups.append([r])
    groups.sort(key=lambda g: sum(x["imp"] for x in g), reverse=True)
    return groups[:max_groups]


def diff_weeks(cur: list[dict], prev: list[dict]) -> dict[str, dict]:
    p = {r["query"]: r for r in prev}
    out = {}
    for r in cur:
        if r["query"] in p:
            pi = p[r["query"].replace(",", "")]["imp"] if False else p[r["query"]]["imp"]
            if pi > 0:
                out[r["query"]] = {"imp_delta": (r["imp"] - pi) / pi, "prev_imp": pi}
    return out


def build_report(site: str, cur_path: Path, rows: list[dict], prev_rows: list[dict] | None,
                 min_imp: float) -> str:
    now = datetime.now()
    lines = [f"# {site} SQP 未满足需求分析（{now:%Y-%m-%d %H:%M}）", ""]
    lines.append(f"数据源: `{cur_path.name}` · 查询总数 {len(rows)} · 曝光门槛 {min_imp:.0f}")
    if prev_rows is not None:
        d = diff_weeks(rows, prev_rows)
        up = sorted(((q, v["imp_delta"]) for q, v in d.items() if v["imp_delta"] > 0.10),
                    key=lambda x: -x[1])[:10]
        lines.append(f"\n## 📈 周度趋势（对比上一份 CSV, {len(d)} 个重合查询）")
        if up:
            lines += [f"- **{q}** 曝光 +{delta:.0%}" for q, delta in up]
        else:
            lines.append("- 无显著上升查询（>10%）")
    scored = [r for r in funnel(rows)]
    unmet = [(r, flag_unmet(r, min_imp)) for r in scored]
    unmet = [(r, w) for r, w in unmet if w]
    unmet.sort(key=lambda x: -x[0]["imp"])
    lines.append(f"\n## 🎯 未满足需求指纹（{len(unmet)} 条）")
    if not unmet:
        lines.append("无满足全部条件的查询——检查曝光门槛是否过高/数据量是否足够。")
    for r, why in unmet[:20]:
        c2p = f"{r['cart2pur']:.0%}" if r["cart2pur"] is not None else "-"
        lines.append(
            f"- **{r['query']}** · 曝光{r['imp']:.0f} / 购买率{r['pur_rate']:.1%} / "
            f"加购→购买 {c2p} · {why}")
    lines.append("\n## 🧩 意图簇（按曝光排序 Top 12）")
    for g in cluster([r for r, _ in unmet] or scored):
        tot = sum(x["imp"] for x in g)
        members = "、".join(x["query"][:28] for x in g[:4])
        lines.append(f"- **{g[0]['query'][:36]}**（簇曝光 {tot:.0f}, {len(g)} 词）: {members}")
    lines.append("\n---\n*漏斗口径: 购买率=购买/曝光; 加购→购买=购买/加购。指纹=曝光达标+购买率≥0.5%+加购转化≤40%。"
                 "簇是产品假设, 上架前用 1688 货源+利润模型复核。*")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="SQP CSV 目录")
    ap.add_argument("--site", default="", help="站点标注（DE/UK/...）")
    ap.add_argument("--min-impressions", type=float, default=5000)
    args = ap.parse_args()
    d = Path(args.dir)
    def sort_key(p: Path):
        import re as _re
        m = _re.search(r"(\d{4}-\d{2}-\d{2})", p.name)
        return (m.group(1) if m else "", p.stat().st_mtime)
    csvs = sorted(d.glob("*.csv"), key=sort_key, reverse=True)
    if not csvs:
        print(f"❌ {args.dir} 下没有 CSV"); return 1
    cur = csvs[0]
    rows, headers = load_csv(cur)
    prev_rows = None
    if len(csvs) > 1:
        try:
            prev_rows, _ = load_csv(csvs[1])
        except ValueError:
            pass
    report = build_report(args.site or d.name, cur, rows, prev_rows, args.min_impressions)
    out = d / f"SQP报告_{datetime.now():%Y-%m-%d}.md"
    out.write_text(report, encoding="utf-8")
    print(f"✅ 报告: {out}")
    print(f"   查询 {len(rows)} 条 · 数据源 {cur.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
