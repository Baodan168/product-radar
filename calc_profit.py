#!/usr/bin/env python3
"""统一利润计算 CLI — 选品雷达和选品发现共用。

真正的实现在 scanner.calc_profit（读 config.json cost_structure，单一来源）。
本文件只是命令行入口，别在这里再写第二套成本模型——
2026-12-05 清理（同步DE站单一来源模式）：旧 GBP 硬编码 COST 表已删，
此前与 scanner.py 内联实现双口径并存，数字会漂移。

用法: python3 calc_profit.py <price_gbp> [category]
输出: JSON格式的利润明细
"""
import json
import sys

from scanner import calc_profit as _calc_profit  # 单一利润实现，禁止在本文件重写


def calc_profit(price_gbp, category="general", sourcing_gbp=None):
    """兼容旧签名。sourcing_gbp 已废弃（scanner 实现从 config 取默认采购价）。"""
    result = _calc_profit(price_gbp, category)
    result.setdefault("margin_pct", f"{result.get('margin', 0) * 100:.1f}%")
    return result


if __name__ == "__main__":
    price = float(sys.argv[1]) if len(sys.argv) > 1 else 7.50
    category = sys.argv[2] if len(sys.argv) > 2 else "general"
    print(json.dumps(calc_profit(price, category), ensure_ascii=False, indent=2))
