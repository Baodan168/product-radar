#!/usr/bin/env python3
"""bestseller_snapshot.py — UK 站畅销榜快照 + 趋势 diff（P1，2026-12-05）

背景：Amazon 榜单无记忆，Movers & Shakers 是低基数放大器（几十件销量
就能刷出大涨幅），单日上榜≠真趋势。本脚本每天对已验证的 UK 榜单类目
抓 Top50 快照，落盘后与昨天 diff：
  - 新上榜 ASIN（今日有、昨日无）
  - 连续上榜 streak ≥2 的 ASIN（连续多日上榜 = 真实趋势的最便宜过滤）

产出：
  data/bestseller_snapshots/{YYYY-MM-DD}.json   全量快照
  data/bestseller_snapshots/trend_digest.json   趋势摘要（供发现 cron 读取）

抓取通道（2026-12-10 优化）：抓类目前先预热 CloakBrowser 会话（访问首页
建 cookie，后续页复用同一 thread-local context，冷请求是 UK 高失败率主因）；
每页 CloakBrowser 主通道 + BrowserAct 兜底（原单一通道被拦即失败）。
UK 反爬最严，curl_cffi 直连必被拦（3.8KB 挑战页）。

用法: python3 bestseller_snapshot.py
"""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

BASE = Path(__file__).parent
sys.path.insert(0, str(BASE / "sources"))
from amazon_uk import _cloakbrowser_fetch, _get_browser, AMAZON_URLS  # noqa: E402

SNAP_DIR = BASE / "data" / "bestseller_snapshots"
TOP_N = 50


def parse_bestsellers(html):
    """从榜单页提取 [(rank, asin, title)]，按榜单顺序。

    DE 榜单页结构（2026-12-05 实测）：div.zg-grid-general-faceout[data-asin]，
    标题在子 img alt。无 #zg-ordered-list（UK 结构）。单页约 30 个 ASIN。
    """
    soup = BeautifulSoup(html, "lxml")
    els = soup.select("div.zg-grid-general-faceout[data-asin]")
    if not els:
        els = [el for el in soup.select("[data-asin]") if el.get("data-asin")]
    items = []
    for el in els:
        asin = el.get("data-asin")
        if not asin or len(asin) != 10:
            continue
        img = el.find("img")
        title = str(img.get("alt") or "").strip() if img else ""
        if not title:
            continue
        # 2026-12-08: 顺带提取主图 URL（榜单页自带，零额外请求，供平台页快照板块展示）
        img_url = ""
        if img:
            src = img.get("src") or img.get("data-src") or ""
            if src.startswith("http") and "amazon" in src:
                img_url = src
        items.append((len(items) + 1, asin, title, img_url))
        if len(items) >= TOP_N:
            break
    return items


def load_snapshots():
    """按日期加载已有快照，返回 {date: {cat: [asin...]}}。"""
    out = {}
    if not SNAP_DIR.is_dir():
        return out
    for f in sorted(SNAP_DIR.glob("202*-*-*.json")):
        if f.name == "trend_digest.json":
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            out[d["date"]] = d
        except Exception:
            continue
    return out


def compute_streak(asin, snapshots, date, channel="categories"):
    """ASIN 截至 date 的连续上榜天数（含当日，按快照日倒序数）。

    channel="categories"=畅销榜(bsr)，"new_releases"=新品榜；两榜 streak 独立计算。
    """
    streak = 0
    cur = date
    while True:
        snap = snapshots.get(cur.strftime("%Y-%m-%d"))
        if not snap:
            break
        ch = snap.get(channel, {})
        cats = {c: [it["asin"] for it in ch.get(c, [])] for c in ch}
        if any(asin in v for v in cats.values()):
            streak += 1
            cur -= timedelta(days=1)
        else:
            break
    return streak


def _fetch_page_uk(url):
    """UK 快照专用抓取：CloakBrowser 主通道 + BrowserAct 兜底。

    2026-12-10 优化：原脚本只用 _cloakbrowser_fetch 单一通道，被拦即失败。
    BrowserAct 指纹不同（慢但能过），作为兜底通道。预热见 main()。
    """
    html = _cloakbrowser_fetch(url)
    if html:
        return html
    # 兜底：BrowserAct（慢，不同指纹）
    try:
        from browseract_fetcher import is_available, fetch_page_html
        if is_available():
            html = fetch_page_html(url)
            if html:
                print(f"  BrowserAct 兜底 OK (len={len(html)})", file=sys.stderr)
                return html
    except Exception as e:
        print(f"  BrowserAct 兜底异常: {str(e)[:60]}", file=sys.stderr)
    return ""


def main():
    today = datetime.now()
    today_str = today.strftime("%Y-%m-%d")
    SNAP_DIR.mkdir(parents=True, exist_ok=True)

    # 双渠道（2026-12-08）：畅销榜 bsr + 新品榜 new_releases，白名单类目对齐
    # 白名单 8 个核心类目（对齐发现轮换表），避免全量抓触发反爬/超时
    PRIORITY_CATS = ['Kitchen|bsr', 'Garden|bsr', 'DIY|bsr', 'Sports|bsr', 'Cleaning|bsr', 'Office|bsr', 'Pets|bsr', 'Crafts|bsr']
    bsr_cats = {k: v for k, v in AMAZON_URLS.items() if k in PRIORITY_CATS}
    nr_keys = {k.replace("|bsr", "|new_releases") for k in PRIORITY_CATS}
    nr_cats = {k: v for k, v in AMAZON_URLS.items() if k in nr_keys}
    channels = [("categories", "畅销榜", bsr_cats), ("new_releases", "新品榜", nr_cats)]
    snapshot = {"date": today_str, "fetched_at": today.isoformat(timespec="seconds"),
                "categories": {}, "new_releases": {}}
    n_pages = len(bsr_cats) + len(nr_cats)
    print(f"📸 UK 榜单快照 {today_str}（{len(bsr_cats)}+{len(nr_cats)} 个类目页，双渠道）...")
    import time, random
    # 2026-12-10: 会话预热——先访问 UK 首页建 cookie，后续类目页复用同一
    # thread-local 浏览器 context（冷请求是 UK 高失败率主因，DE 同款范式）。
    # 预热失败不致命，继续走原逻辑。
    try:
        browser, ctx = _get_browser()
        page = ctx.new_page()
        page.goto("https://www.amazon.co.uk/", timeout=30000)
        page.wait_for_timeout(1500)
        try:
            accept = page.query_selector("#sp-cc-accept")
            if accept:
                accept.click()
                page.wait_for_timeout(500)
        except Exception:
            pass
        page.close()
        print("  🔥 UK 会话已预热（首页 cookie 已建）", file=sys.stderr)
    except Exception as e:
        print(f"  🔥 UK 预热失败，按原逻辑冷启动: {str(e)[:60]}", file=sys.stderr)
    # 2026-12-07: 间隔加大+随机抖动（Amazon 限流按短窗口频率触发），重试 20-30s、类目间 25-45s。
    # 2026-12-08 页数翻倍（bsr+nr），deadline 480→840s，仍留足发现任务前窗口
    deadline = time.time() + 840
    _done = 0
    for snap_key, label, cats in channels:
        print(f"--- {label} ---")
        for key, url in cats.items():
            if time.time() > deadline:
                print(f"  ⏱️ 时间预算用尽，剩余类目次日补（已完成 {_done}/{n_pages}）")
                break
            cat = key.split("|")[0]
            items = []
            # 每个类目最多 3 次尝试（2026-12-10 对齐 DE），尝试间隔 20-30s 随机，类目间 25-45s 随机
            for attempt in range(3):
                html = _fetch_page_uk(url)
                if html:
                    items = parse_bestsellers(html)
                    if items:
                        break
                if attempt < 2:
                    time.sleep(random.uniform(20, 30))
            snapshot[snap_key][cat] = [{"rank": r, "asin": a, "title": t, "image_url": i} for r, a, t, i in items]
            _done += 1
            if items:
                print(f"  ✅ [{label}] {cat}: {len(items)} 个 ASIN")
            else:
                print(f"  ⚠️ [{label}] {cat}: 3 次尝试均失败（反爬/网络），次日重试")
            time.sleep(random.uniform(25, 45))

    fn = SNAP_DIR / f"{today_str}.json"
    fn.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    print(f"✅ 快照已保存: {fn}")

    # Diff：与最近一个历史快照比较（bsr + nr 双渠道）
    snapshots = load_snapshots()
    prev_dates = sorted(d for d in snapshots if d < today_str)
    digest = {"date": today_str, "prev_date": prev_dates[-1] if prev_dates else None,
              "new_entries": {}, "streak_top": [], "new_entries_nr": {}, "streak_top_nr": []}

    if prev_dates:
        prev = snapshots[prev_dates[-1]]
        for cat, items in snapshot["categories"].items():
            prev_asins = {it["asin"] for it in prev.get("categories", {}).get(cat, [])}
            new_items = [it for it in items if it["asin"] not in prev_asins]
            if new_items:
                digest["new_entries"][cat] = [
                    {"asin": it["asin"], "title": it["title"]} for it in new_items[:15]
                ]
        all_items = [(cat, it) for cat, items in snapshot["categories"].items() for it in items]
        streaks = []
        for cat, it in all_items:
            s = compute_streak(it["asin"], snapshots, today, channel="categories")
            if s >= 2:
                streaks.append({"asin": it["asin"], "title": it["title"], "cat": cat, "streak": s})
        streaks.sort(key=lambda x: (-x["streak"], x["cat"]))
        digest["streak_top"] = streaks[:30]

        # 新品榜渠道 diff（2026-12-08 加；历史快照无 new_releases 键 → 首日全为新上榜，自然爬坡）
        for cat, items in snapshot["new_releases"].items():
            prev_asins = {it["asin"] for it in prev.get("new_releases", {}).get(cat, [])}
            new_items = [it for it in items if it["asin"] not in prev_asins]
            if new_items:
                digest["new_entries_nr"][cat] = [
                    {"asin": it["asin"], "title": it["title"]} for it in new_items[:15]
                ]
        all_nr = [(cat, it) for cat, items in snapshot["new_releases"].items() for it in items]
        streaks_nr = []
        for cat, it in all_nr:
            s = compute_streak(it["asin"], snapshots, today, channel="new_releases")
            if s >= 2:
                streaks_nr.append({"asin": it["asin"], "title": it["title"], "cat": cat, "streak": s})
        streaks_nr.sort(key=lambda x: (-x["streak"], x["cat"]))
        digest["streak_top_nr"] = streaks_nr[:30]
    else:
        digest["note"] = "首次快照，无历史 diff（次日开始产出趋势）"

    dfn = SNAP_DIR / "trend_digest.json"
    dfn.write_text(json.dumps(digest, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n===== 趋势摘要 =====")
    if digest.get("new_entries"):
        print("新上榜：")
        for cat, items in digest["new_entries"].items():
            for it in items[:5]:
                print(f"  [{cat}] {it['asin']} {it['title'][:50]}")
    if digest.get("streak_top"):
        print("连续上榜≥2天（真实趋势候选）：")
        for it in digest["streak_top"][:10]:
            print(f"  {it['streak']}天 [{it['cat']}] {it['asin']} {it['title'][:50]}")
    if digest.get("new_entries_nr"):
        print("新品榜-新上榜：")
        for cat, items in digest["new_entries_nr"].items():
            for it in items[:3]:
                print(f"  [{cat}] {it['asin']} {it['title'][:50]}")
    if digest.get("streak_top_nr"):
        print("新品榜-连续上榜≥2天：")
        for it in digest["streak_top_nr"][:5]:
            print(f"  {it['streak']}天 [{it['cat']}] {it['asin']} {it['title'][:50]}")
    if digest.get("note"):
        print(digest["note"])
    print(f"✅ 摘要已保存: {dfn}")

    # 2026-12-08: 榜单快照板块——数据落盘后同步生成平台页并增量部署
    # （github_api_push 是 hash 增量，platform.html 变了才推；失败不致命，扫描 cron 会补推）
    try:
        import subprocess as sp
        r1 = sp.run(["python3", "generate_platform.py"], capture_output=True, text=True, timeout=180)
        if r1.returncode == 0:
            r2 = sp.run(["python3", "github_api_push.py", f"snapshot-trends {today_str}"],
                        capture_output=True, text=True, timeout=240)
            if r2.returncode == 0:
                print("✅ 榜单快照板块已生成并部署", file=sys.stderr)
            else:
                print(f"⚠️ 快照板块部署失败（扫描cron会补推）: {r2.stderr[-150:]}", file=sys.stderr)
        else:
            print(f"⚠️ 快照板块平台页生成失败（数据已存）: {r1.stderr[-150:]}", file=sys.stderr)
    except Exception as e:
        print(f"⚠️ 快照板块管道异常（不影响快照数据）: {str(e)[:100]}", file=sys.stderr)


if __name__ == "__main__":
    main()
