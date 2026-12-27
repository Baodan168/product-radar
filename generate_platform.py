#!/usr/bin/env python3
"""
Product Selection Platform — Unified HTML Generator V5
Discovery = keyword/demand-centric with Amazon/1688 search links
Radar = product-centric with simple cards
Kanban = pipeline board with metrics + search
Both sections support date filtering.
"""

import json
import re
import urllib.parse, sys, html as htmlmod, glob
from datetime import datetime
from pathlib import Path

from season_engine import get_upcoming_events
from success_tracker import calculate_metrics
from platform_search import build_search_index
from festival_engine import load_festivals, generate_festival_html
from oa import render

BASE = Path(__file__).parent



def _consolidate_past_months(data_dict):
    """Merge dates from past months (e.g. 2026-06-*) into monthly keys (e.g. 2026-06)."""
    current_month = datetime.now().strftime('%Y-%m')
    monthly = {}  # month_key -> merged data
    to_remove = []

    for date_key in list(data_dict.keys()):
        # Only process full date keys (YYYY-MM-DD)
        if not (len(date_key) == 10 and date_key[4] == '-' and date_key[7] == '-'):
            continue
        month_key = date_key[:7]
        if month_key >= current_month:
            continue  # current/future month, keep daily
        if month_key not in monthly:
            monthly[month_key] = {
                'products': [],
                'scan_date': month_key,
                'scan_time': '',
            }

        src = data_dict[date_key]
        # Merge products (dedup by ASIN)
        existing_asins = {p.get('asin') for p in monthly[month_key].get('products', []) if p.get('asin')}
        for p in src.get('products', []):
            if p.get('asin') and p['asin'] not in existing_asins:
                monthly[month_key].setdefault('products', []).append(p)
                existing_asins.add(p['asin'])
        # Merge insights (dedup by keyword)
        existing_kws = {i.get('keyword') for i in monthly[month_key].get('insights', []) if i.get('keyword')}
        for i in src.get('insights', []):
            if i.get('keyword') and i['keyword'] not in existing_kws:
                monthly[month_key].setdefault('insights', []).append(i)
                existing_kws.add(i['keyword'])
        # Carry over trend_forecast if any
        if src.get('trend_forecast') and not monthly[month_key].get('trend_forecast'):
            monthly[month_key]['trend_forecast'] = src['trend_forecast']

        to_remove.append(date_key)

    for d in to_remove:
        del data_dict[d]
    data_dict.update(monthly)
    return data_dict


def load_all_radar():
    """Load all radar scans, return dict keyed by date. Only include dates with new products. Merge same-day scans."""
    data_dir = BASE / 'data' / 'channels'
    result = {}
    for f in sorted(data_dir.glob('*.json')):
        if '-rejected' in f.name or '-trends' in f.name or '-raw' in f.name:
            continue
        try:
            data = json.loads(f.read_text(encoding='utf-8'))
            if 'products' in data and data.get('scan_date'):
                # 规范化 sources：历史数据曾写入 dict（如 {'type':'keyword_scan',...}），
                # 前端按字符串数组渲染，非字符串会抛 TypeError 中断整页渲染
                for p in data.get('products', []):
                    srcs = p.get('sources')
                    if isinstance(srcs, list):
                        p['sources'] = [s if isinstance(s, str) else (s.get('source') if isinstance(s, dict) else str(s)) for s in srcs]
                date = data['scan_date']
                if date in result:
                    # 同一天的多个文件，合并产品（去重）
                    existing_asins = {p.get('asin') for p in result[date]['products'] if p.get('asin')}
                    for p in data['products']:
                        if p.get('asin') and p['asin'] not in existing_asins:
                            result[date]['products'].append(p)
                            existing_asins.add(p['asin'])
                else:
                    result[date] = data
        except (json.JSONDecodeError, KeyError):
            continue

    # 合并过去月份（如6月）到月度 key
    result = _consolidate_past_months(result)

    # 过滤：保留所有有扫描记录的日期；products 只保留新品（is_new=True）
    # 2026-08-03: has_scan=True 标记该日期确实有扫描（零新品日 products=[] 也保留，
    # 前端据此显示「今日暂无新品推荐」而非回退其他日期 / 误判为无数据）
    filtered = {}
    for date, data in result.items():
        products = data.get('products', [])
        new_products = [p for p in products if p.get('is_new') == True]
        data['products'] = new_products
        data['has_scan'] = True
        filtered[date] = data

    return filtered


def load_all_discovery():
    """Load all discovery data, return dict keyed by date."""
    disc_dir = BASE / 'data' / 'discovery'
    if not disc_dir.exists():
        return {}
    result = {}
    for f in sorted(disc_dir.glob('*.json')):
        try:
            data = json.loads(f.read_text(encoding='utf-8'))
            if data.get('scan_date'):
                result[data['scan_date']] = data
        except (json.JSONDecodeError, KeyError):
            continue
    # 合并过去月份到月度 key
    result = _consolidate_past_months(result)
    return result




def load_snapshot_trends():
    """加载榜单快照趋势板块数据（2026-12-08，双渠道 bsr+nr）。

    来源：data/bestseller_snapshots/trend_digest.json
    主图/排名从最新快照 JSON 按 (渠道,类目,ASIN) 映射。
    """
    snap_dir = BASE / 'data' / 'bestseller_snapshots'
    digest_file = snap_dir / 'trend_digest.json'
    if not snap_dir.is_dir() or not digest_file.exists():
        return {}
    try:
        digest = json.loads(digest_file.read_text(encoding='utf-8'))
    except Exception:
        return {}
    # 最新快照：建 (渠道, cat, asin) -> (image_url, rank) 映射
    img_map, rank_map = {}, {}
    for f in sorted(snap_dir.glob('202*-*-*.json'), reverse=True):
        if f.name == 'trend_digest.json':
            continue
        try:
            latest = json.loads(f.read_text(encoding='utf-8'))
            if latest.get('date'):
                for ch_key in ('categories', 'new_releases'):
                    for cat, items in latest.get(ch_key, {}).items():
                        for it in items:
                            img_map[(ch_key, cat, it.get('asin'))] = it.get('image_url', '')
                            rank_map[(ch_key, cat, it.get('asin'))] = it.get('rank', 0)
                break
        except Exception:
            continue

    def _mk_entries(entries, ch_key):
        out = []
        for cat, items in (entries or {}).items():
            for it in items:
                out.append({
                    'cat': cat,
                    'rank': rank_map.get((ch_key, cat, it.get('asin')), 0),
                    'asin': it.get('asin', ''),
                    'title': it.get('title', ''),
                    'image_url': img_map.get((ch_key, cat, it.get('asin')), ''),
                })
        return out

    def _mk_streak(items, ch_key):
        return [{**it,
                 'image_url': img_map.get((ch_key, it.get('cat'), it.get('asin')), ''),
                 'rank': rank_map.get((ch_key, it.get('cat'), it.get('asin')), 0)}
                for it in (items or [])]

    return {
        'date': digest.get('date', ''),
        'prev_date': digest.get('prev_date') or '',
        'note': digest.get('note', ''),
        'bsr': {'new_entries': _mk_entries(digest.get('new_entries'), 'categories'),
                'streak_entries': _mk_streak(digest.get('streak_top'), 'categories')},
        'nr': {'new_entries': _mk_entries(digest.get('new_entries_nr'), 'new_releases'),
               'streak_entries': _mk_streak(digest.get('streak_top_nr'), 'new_releases')},
    }


def _extract_forecast_text(forecast):
    """统一 trend_forecast 输出为字符串。

    历史数据是 plain string，2026-09-02 起改为 dict {'forecast_text': '...'}。
    前端 platform.js 期望 string，dict 会被 esc() 渲染为 '[object Object]'。
    """
    if isinstance(forecast, dict):
        return forecast.get('forecast_text', '')
    return forecast or ''


def generate_platform_html(radar_all=None, discovery_all=None, output_path=None):
    now = datetime.now()
    scan_date = now.strftime('%Y-%m-%d')
    scan_time = now.strftime('%H:%M')

    radar_all = radar_all or {}
    discovery_all = discovery_all or {}

    # Separate dates for radar and discovery。
    # 2026-11-11 修复:只保留标准日键(YYYY-MM-DD)。_consolidate_past_months 会把
    # 过去月份合并成 "YYYY-MM" 月桶,字符串排序里 "2026-10" > "2026-11-11"
    # ('-'(45) < '0'(48)),月桶排到最前,页面默认打开就选中月桶
    # (趋势119条/雷达214条,11-01起爆发)。
    # 2026-12-03 修复:日期「列表」纳入月份桶键(数据侧curDate默认仍锁日键,
    # 11-11劫持防护保留)——归档月份否则在前端完全无入口(DE站12-03实修同步)。
    _day_re = re.compile(r'^\d{4}-\d{2}-\d{2}$')
    _month_re = re.compile(r'^\d{4}-\d{2}$')
    radar_dates = sorted((k for k in radar_all.keys() if _day_re.match(k) or _month_re.match(k)), reverse=True)
    discovery_dates = sorted((k for k in discovery_all.keys() if _day_re.match(k) or _month_re.match(k)), reverse=True)
    # Keep all_dates for backward compatibility
    all_dates = sorted(set(radar_dates + discovery_dates), reverse=True)

    # Build radar JS data (minimal subset for client)
    radar_js = {}
    for date, data in radar_all.items():
        # 2026-12-04 真实信号: 品龄(首见至今天数,月度桶跳过)
        if len(date) == 10:
            for p in data.get('products', []):
                try:
                    p['age_days'] = max(0, (datetime.strptime(date[:10], '%Y-%m-%d') - datetime.strptime((p.get('first_seen') or date)[:10], '%Y-%m-%d')).days)
                except ValueError:
                    p['age_days'] = None
        radar_js[date] = {
            'products': data.get('products', []),
            'stats': data.get('stats', {}),
            'scan_time': data.get('scan_time', ''),
            # 2026-08-03: 零新品日标记，前端据此显示「今日暂无新品推荐」
            'has_scan': data.get('has_scan', True),
        }

    # 2026-12-04 真实信号层: 趋势规范化(46种自由文本→4档)+词龄+跨季复现;真7d/30d序列由SQP线补
    _kw_hist = {}
    for _d, _dd in discovery_all.items():
        for _i in _dd.get('insights', []):
            _k = (_i.get('keyword_cn') or _i.get('keyword') or '').split(' / ')[0].strip().lower()
            if _k: _kw_hist.setdefault(_k, []).append(_d)
    def _norm_trend(t):
        t = (t or '').lower()
        if any(x in t for x in ('peak', '峰值', '见顶')): return 'peak'
        if any(x in t for x in ('down', '回落', '下滑', 'declin', 'falling')): return 'down'
        if any(x in t for x in ('up', 'rising', '上升', '涨', 'surging', 'surge', 'soar', 'ascending')): return 'up'
        return 'stable'
    def _max_gap(occ):
        ds = sorted(datetime.strptime(o[:7] + ('-01' if len(o) == 7 else ''), '%Y-%m-%d') for o in occ)
        return max(((b - a).days for a, b in zip(ds, ds[1:])), default=0)

    # Build discovery JS data, converting products to insights format if needed
    discovery_js = {}
    for date, data in discovery_all.items():
        insights = data.get('insights', [])

        # If discovery file has products but no insights, convert them
        if not insights and 'products' in data:
            for p in data['products']:
                insights.append({
                    'keyword': p.get('name', '')[:40],
                    'keyword_cn': '',
                    'demand_signals': p.get('sources', []),
                    'trend_score': p.get('score', 0),
                    'trend_direction': 'stable',
                    'reason': p.get('reason', ''),
                    'action': '',
                    'amazon_keyword': p.get('name', '').split(',')[0].strip(),
                    'amazon_search_url': p.get('amazon_url', ''),
                    'search_1688': '',
                    'competition': '',
                })

        # Pre-encode 1688 search URLs in GBK
        for ins in insights:
            kw = ins.get('search_1688') or ins.get('keyword_cn') or ins.get('keyword') or ''
            if kw:
                gbk_kw = urllib.parse.quote(kw, encoding='gbk', safe='', errors='replace')
                ins['search_1688_url'] = f'https://s.1688.com/selloffer/offer_search.htm?keywords={gbk_kw}'
            else:
                ins['search_1688_url'] = ''
            _k = (ins.get('keyword_cn') or ins.get('keyword') or '').split(' / ')[0].strip().lower()
            _occ = _kw_hist.get(_k, [])
            ins['trend_norm'] = _norm_trend(ins.get('trend_direction'))
            ins['kw_seen'] = len(_occ)
            ins['kw_gap'] = _max_gap(_occ) if len(_occ) > 1 else 0
            ins['kw_recur'] = ins['kw_gap'] >= 14

        discovery_js[date] = {
            'insights': insights,
            'trend_forecast': _extract_forecast_text(data.get('trend_forecast', '')),
            'scan_time': data.get('scan_time', ''),
        }

    # Serialize to JSON for embedding
    radar_json = json.dumps(radar_js, ensure_ascii=False)

    # Write RADAR_ALL to separate JS file (reduce HTML from 1.45MB to ~630KB)
    radar_js_path = BASE / 'output' / 'data' / 'radar-all.js'
    radar_js_path.parent.mkdir(parents=True, exist_ok=True)
    radar_js_path.write_text(f'window.RADAR_ALL = {radar_json};', encoding='utf-8')

    discovery_json = json.dumps(discovery_js, ensure_ascii=False)
    dates_json = json.dumps(all_dates, ensure_ascii=False)
    radar_dates_json = json.dumps(radar_dates, ensure_ascii=False)
    discovery_dates_json = json.dumps(discovery_dates, ensure_ascii=False)
    # Phase 2.3: 错误可观测化 — 收集加载失败信息供 debug 区展示
    _load_errors = []
    try:
        season_events = get_upcoming_events(90)
    except Exception as e:
        season_events = []
        _load_errors.append(f"season_events: {e}")
        print(f"⚠️ season_events load failed: {e}", file=sys.stderr)
    try:
        metrics = calculate_metrics()
    except Exception as e:
        metrics = {}
        _load_errors.append(f"metrics: {e}")
        print(f"⚠️ metrics load failed: {e}", file=sys.stderr)
    try:
        search_index = build_search_index()
    except Exception as e:
        search_index = {"generated": "", "total": 0, "entries": []}
        _load_errors.append(f"search_index: {e}")
        print(f"⚠️ search_index load failed: {e}", file=sys.stderr)

    season_json = json.dumps(season_events, ensure_ascii=False)
    metrics_json = json.dumps(metrics, ensure_ascii=False)
    search_json = json.dumps(search_index.get('entries', []), ensure_ascii=False)
    
    # Load Festival Planner data
    try:
        festivals = load_festivals()
        festival_html = generate_festival_html(festivals)
        festival_count = len(festivals)
        # Serialize festivals for frontend kanban (minimal fields only)
        # Pre-encode 1688 URLs in GBK to avoid garbled text
        festivals_payload = [
            {"id": f.get("id",""), "name": f.get("name",""), "icon": f.get("icon",""),
             "date": f.get("date",""), "importance": f.get("importance",""),
             "products": [{"sku": p.get("sku",""), "keywords": p.get("keywords",[]),
                           "category": p.get("category",""), "margin": p.get("margin",""),
                           "sourcing": p.get("sourcing",""), "matchScore": p.get("matchScore",0),
                           "aliUrl": "https://s.1688.com/selloffer/offer_search.htm?keywords=" + urllib.parse.quote(
                               (p.get("sourcing","").split("1688:")[1].strip() if "1688:" in p.get("sourcing","") else p.get("sku","")),
                               encoding='gbk', safe='', errors='replace')}
                          for p in f.get("products",[])]}
            for f in festivals
        ]
        festivals_json = json.dumps(festivals_payload, ensure_ascii=False)
    except Exception as e:
        festivals = []
        festivals_payload = []
        festivals_json = '[]'
        festival_html = '<div class="empty">节日数据加载失败</div>'
        festival_count = 0
        _load_errors.append(f"festivals: {e}")
        print(f"⚠️ festivals load failed: {e}", file=sys.stderr)

    _load_errors_json = json.dumps(_load_errors, ensure_ascii=False)

    # Write DISC_ALL and FESTIVALS to separate JS files (reduce HTML size).
    # 走 write_data_js 而不是裸 write_text：数据源挂掉时会返回空列表，
    # 裸写会把好数据覆盖成 []，页面照常生成、只是 Tab 空了，很难发现。
    from oa.safe_write import write_data_js
    # 护栏按 insights/products 记录总数比较（见 safe_write._record_count）：
    # 月度合并压键数不压记录数，默认 0.5 即可放行，无需放宽比例。
    write_data_js(BASE / 'output' / 'data' / 'disc-all.js', 'DISC_ALL', discovery_js)
    # 榜单快照趋势板块数据（2026-12-08）：独立外置 JS，走护栏
    snapshot_all = load_snapshot_trends()
    write_data_js(BASE / 'output' / 'data' / 'snapshot-all.js', 'SNAP_ALL', snapshot_all)
    from cplus.gen import build
    build(BASE, snapshot_all)
    write_data_js(BASE / 'output' / 'data' / 'search-index.js', '__SEARCH_DATA__', search_index)  # 12-03瘦身:搜索索引1.2MB外置懒加载
    (BASE / 'output' / 'data' / 'festival-tab.html').write_text(festival_html, encoding='utf-8'); ok, note = write_data_js(BASE / 'output' / 'data' / 'festivals.js', 'FESTIVALS', festivals_payload)  # 12-03瘦身:节日HTML外置首开注入
    if not ok:
        _load_errors.append(note)
        _load_errors_json = json.dumps(_load_errors, ensure_ascii=False)

    # 页面装配交给模板 + 外部 JS。
    # 原来这里是一段 840 行的 f-string，HTML/CSS/JS 全混在里面，每个花括号
    # 都要写成双份，四种输出语境共用一个 esc() —— audit P0/P3 的直接成因。
    platform_data = {
        'DATES': all_dates,
        'RADAR_DATES': radar_dates,
        'DISC_DATES': discovery_dates,
        'SEASON_EVENTS': season_events,
        'METRICS': metrics,
        'LOAD_ERRORS': _load_errors,
    }

    html = render.render(
        'platform.html',
        scan_date=render.h(scan_date),
        festival_count=festival_count,
        festival_html=festival_html,
        platform_data=render.js(platform_data),
        asset_version=now.strftime('%Y%m%d%H%M'),
    )

    if not output_path:
        output_path = str(BASE / 'output' / 'platform.html')
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(html, encoding='utf-8')

    # assets/ 要随产物一起部署，否则线上页面没有 JS
    import shutil
    asset_dst = BASE / 'output' / 'assets'
    asset_dst.mkdir(parents=True, exist_ok=True)
    for f in (BASE / 'assets').glob('*.js'):
        shutil.copy2(f, asset_dst / f.name)

    return output_path


if __name__ == '__main__':
    radar_all = load_all_radar()
    discovery_all = load_all_discovery()
    out = generate_platform_html(radar_all, discovery_all)
    r_dates = len(radar_all)
    d_dates = len(discovery_all)
    print(f'✅ {out}', file=sys.stderr)
    print(f'   Radar: {r_dates} dates | Discovery: {d_dates} dates', file=sys.stderr)
    print(json.dumps({'output': out, 'radar_dates': r_dates, 'discovery_dates': d_dates}))
