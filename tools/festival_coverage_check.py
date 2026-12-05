#!/usr/bin/env python3
"""节日日历覆盖巡检（2026-12-05 三站同步，通用版）。

用途：防节日数据覆盖断档 —— 未来 12 个整月里出现「零事件月」即告警，
外加事件名撞禁选词检查。AU 站有带 --apply 克隆规则的增强版
（tools/festival_calendar_check.py）；本脚本是 UK/DE 的通用覆盖核对，
只提醒不自动补齐，补数据由人工/Agent 编辑数据源后 commit+push。

退出码恒为 0；stdout 为空 = 覆盖完好（cron 静默不投递）。
"""
import json
import sys
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
from festival_engine import load_festivals  # noqa: E402


def month_key(d: date) -> str:
    return f'{d.year}-{d.month:02d}'


def next_months(n=12):
    today = date.today()
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append(f'{y}-{m:02d}')
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


def main():
    try:
        # festival_engine 会往 stdout 打 ℹ️ 数据源信息行——捕获掉，
        # 保持「空输出=静默」的 cron 语义
        import io, contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            festivals = load_festivals()
    except Exception as e:
        print(f'❌ 节日数据加载失败: {e} — 数据源文件损坏或被移走，立即检查')
        return 0
    if not festivals:
        print('❌ 节日数据为空（load_festivals 返回 []）——所有数据源都没读到，节日板块已断管')
        return 0

    windows = next_months(12)
    by_month = {}
    undated = 0
    for f in festivals:
        d = f.get('date') or ''
        try:
            k = month_key(date.fromisoformat(d))
        except ValueError:
            undated += 1
            continue
        by_month.setdefault(k, []).append(f.get('name') or f.get('event_name') or '?')

    alerts = []
    gaps = [w for w in windows if not by_month.get(w)]
    if gaps:
        alerts.append(f'❌ 未来12个月覆盖缺口（{len(gaps)} 个月零事件）: {", ".join(gaps)}')
    if undated:
        alerts.append(f'⚠️ {undated} 个事件日期格式异常（非 YYYY-MM-DD），无法纳入覆盖统计')

    # 禁选词冲突
    try:
        cfg = json.loads((BASE / 'config.json').read_text(encoding='utf-8'))
        forbidden = [w.lower() for w in cfg.get('forbidden_keywords', []) if len(w) >= 3]
        # 已知误伤豁免：Tree Dressing Day 是「装扮树」节日，'dress' 禁词针对服装类目
        EXEMPT_NAME_SUBSTRINGS = ('tree dressing',)
        for k in windows:
            for name in by_month.get(k, []):
                low = name.lower()
                if any(x in low for x in EXEMPT_NAME_SUBSTRINGS):
                    continue
                hit = [w for w in forbidden if w in low]
                if hit:
                    alerts.append(f'⚠️ {k} 节日「{name}」撞禁选词 {hit} — 确认是否该入禁选词库')
    except (OSError, json.JSONDecodeError):
        pass

    if alerts:
        print(f'🗓 节日覆盖巡检 | {date.today().isoformat()} | 数据源事件总数 {len(festivals)}')
        print('\n'.join(alerts))
        print('\n补齐方式：编辑本站节日数据源（UK=uk-festival-planner/index.html，DE=data/de_festivals_data.js）→ 重新生成 → commit+push。只提醒不决策。')
    # 覆盖完好 → 静默（不打印）


if __name__ == '__main__':
    main()
