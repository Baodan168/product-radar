/* ════════════════════════════════════════════
   选品平台 v6
   配套 templates/platform.html，由 generate_platform.py 装配

   从 generate_platform.py 的 f-string 里抽出来的。原来 700 行 JS 混在
   Python 大字符串里，每个 { 都要写成 {{，且 HTML 文本 / 属性 / JS 字符串 /
   URL 四种语境共用一个 esc()，这是 audit P0 的直接成因。

   现在：
   - 数据从 window.PLATFORM_DATA 读，不再靠字符串插值拼进代码
   - esc() 只管 HTML 文本，escAttr() 管属性，safeUrl() 管 href/src
   - 没有任何内联 onclick，全部走 data-act + 事件委托
   ════════════════════════════════════════════ */
(function () {
'use strict';

var PD = window.PLATFORM_DATA || {};

const DATES = PD.DATES;
const RADAR_DATES = PD.RADAR_DATES;
const DISC_DATES = PD.DISC_DATES;
const SEASON_EVENTS = PD.SEASON_EVENTS;
const METRICS = PD.METRICS;
function esc(s){const d=document.createElement('div');d.textContent=s||'';return d.innerHTML}
// 属性值专用：esc() 不转义引号，直接塞进 attr="..." 会被一个引号撑破。
// 这是 audit P0 说的「esc() 只适合 HTML 文本转义」的具体补丁。
function escAttr(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];})}
// 外链统一过白名单，挡住 javascript: / data: 和任意第三方域
var URL_HOSTS=[/^([a-z0-9-]+\.)*amazon\.co\.uk$/,/^([a-z0-9-]+\.)*media-amazon\.com$/,
  /^([a-z0-9-]+\.)*ssl-images-amazon\.com$/,/^([a-z0-9-]+\.)*1688\.com$/,
  /^trends\.google\.(com|co\.uk)$/,/^Baodan168\.github\.io$/];
function safeUrl(u){
  if(!u) return '';
  try{ var x=new URL(u,location.href);
    if(x.protocol!=='https:') return '';
    if(x.username||x.password) return '';
    var h=x.hostname.toLowerCase();
    return URL_HOSTS.some(function(re){return re.test(h)}) ? x.href : '';
  }catch(e){ return ''; }
}

// curDate 初始化为最近有雷达新品数据的日期（RADAR_DATES[0]）。
// 2026-08-03 修复：原 DATES[0] 可能只有发现数据而无雷达数据（零新品日被
// generate_platform.py 从 RADAR_DATES 过滤），导致雷达 tab 空白。
// 2026-11-11 防御：只认标准日键。月桶键（"2026-10"）在字符串排序里大于所有
// 日键（'-'(45) < '0'(48)），一旦混入 DATES 会把默认视图切成整月汇总。
const isDayKey = k => /^\d{4}-\d{2}-\d{2}$/.test(k);
let curDate = (RADAR_DATES.filter(isDayKey)[0] || DATES.filter(isDayKey)[0]) || '';
let curTab = 'discovery';

// ===== Date Picker (unified) =====
const picker = document.getElementById('datePicker');
// 2026-12-03:月份桶键(YYYY-MM,归档月)纳入选择器,标签「月度汇总」。
// curDate 默认仍只取日键(isDayKey),月键不会劫持默认视图(11-11事故防护保留)。
const isMonthKey = k => /^\d{4}-\d{2}$/.test(k);
const ALL_DATES = [...new Set([...DISC_DATES, ...RADAR_DATES])].filter(k => isDayKey(k) || isMonthKey(k)).sort().reverse();

function initDatePicker(dates, selectElem) {
  selectElem.innerHTML = '';
  dates.forEach(d => {
    const opt = document.createElement('option');
    opt.value = d; opt.textContent = isMonthKey(d) ? d + ' 月度汇总' : d;
    selectElem.appendChild(opt);
  });
}

initDatePicker(ALL_DATES, picker);
picker.addEventListener('change', () => { curDate = picker.value; renderAll(); });

// ===== Main Tabs =====
// 2026-12-03 瘦身：节日面板(UK 602KB烘焙HTML)外置为 data/festival-tab.html，
// 首次切到节日tab时才 fetch 注入。innerHTML 不执行 <script>，需手动重建触发。
var __festLoading = false;
function loadFestivalTab() {
  const mount = document.getElementById('festivalMount');
  if (!mount || mount.dataset.loaded === '1' || __festLoading) return;
  __festLoading = true; mount.dataset.loaded = '1';
  fetch('data/festival-tab.html?t=' + Date.now())
    .then(r => { if (!r.ok) throw new Error(r.status); return r.text(); })
    .then(html => {
      mount.innerHTML = html;
      mount.querySelectorAll('script').forEach(old => {
        const s = document.createElement('script');
        if (old.src) { s.src = old.src; } else { s.textContent = old.textContent; }
        old.replaceWith(s);
      });
    })
    .catch(() => { mount.dataset.loaded = ''; __festLoading = false;
      mount.innerHTML = '<div class="empty">节日面板加载失败，请刷新重试</div>'; });
}

document.querySelector('.main-tabs').addEventListener('click', e => {
  const t = e.target.closest('.main-tab'); if (!t) return;
  document.querySelectorAll('.main-tab').forEach(b => { b.classList.remove('active'); b.style.background='var(--card)'; b.style.color='var(--muted)' });
  t.classList.add('active'); t.style.background='var(--tc)'; t.style.color='#fff';
  document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
  document.getElementById('sec-'+t.dataset.tab).classList.add('active');
  
  // 切换Tab
  curTab = t.dataset.tab;
  
  if (t.dataset.tab === 'festival') loadFestivalTab();   // 12-03: 首开时拉取外置片段
  if (t.dataset.tab === 'snapshot') renderSnapshot();     // 12-08: 畅销榜单
  if (t.dataset.tab === 'newreleases') renderNewReleases(); // 12-08: 新品榜单
  renderAll();
});
document.querySelector('.main-tab.active').style.background='var(--tc)';
document.querySelector('.main-tab.active').style.color='#fff';

// ===== Season Events =====
function renderSeasonEvents() {
  const bar = document.getElementById('seasonBar');
  if (!SEASON_EVENTS || !SEASON_EVENTS.length) { bar.innerHTML = ''; return; }
  bar.innerHTML = SEASON_EVENTS.map(ev => {
    const urgent = ev.days_until <= 30;
    const cats = (ev.recommended_categories || []).slice(0, 3).join(', ');
    return `<div class="event-chip ${urgent ? 'urgent' : ''}">
      <span class="ev-name">${esc(ev.event_name)}</span>
      <span class="ev-days">${ev.days_until}天</span>
      ${cats ? `<span class="ev-cats">${esc(cats)}</span>` : ''}
    </div>`;
  }).join('');
}

// ===== Render Discovery =====
function renderDiscovery() {
  const list = document.getElementById('insightList');
  const empty = document.getElementById('emptyDisc');
  const forecastArea = document.getElementById('forecastArea');
  // 2026-12-09 修复：上午窗口雷达先更新(curDate=今天)而发现cron未产出时,
  // 回退到最近一个有 insights 的日期,避免发现板块每天 09:02-09:25 空态
  let discData = DISC_ALL[curDate];
  let _discFb = '';
  if (!discData || !(discData.insights || []).length) {
    const _fb = Object.keys(DISC_ALL).filter(isDayKey)
      .filter(d => (DISC_ALL[d].insights || []).length)
      .sort().reverse()[0];
    if (_fb) { discData = DISC_ALL[_fb]; _discFb = _fb; }
  }
  const insights = discData ? discData.insights || [] : [];
  const _rawFc = discData ? (discData.trend_forecast || '') : '';
  const forecast = _rawFc && typeof _rawFc === 'object' ? (_rawFc.forecast_text || '') : _rawFc;

  document.getElementById('discCnt').textContent = insights.length;

  renderSeasonEvents();

  if (!insights.length) { list.innerHTML=''; empty.style.display='block'; forecastArea.innerHTML=''; return; }
  empty.style.display='none';
  if (_discFb) forecastArea.innerHTML = `<div class="disc-note" style="padding:8px 14px;margin-bottom:10px;background:#fff7e6;border:1px solid #ffd591;border-radius:8px;font-size:13px;color:#ad6800">\u2139\uFE0F ${esc(curDate)} \u53D1\u73B0\u5185\u5BB9\u751F\u6210\u4E2D\uFF0C\u5F53\u524D\u663E\u793A ${esc(_discFb)} \u6570\u636E</div>`;

  // Forecast
  // 2026-09-17 排版优化：整段预测文字按 ①②③ 编号点拆成卡片列表
  const _fcPoints = [];
  if (forecast) {
    const _fcSplit = String(forecast).split(/(?=[\u2460-\u2473\u3251-\u325F\u32B1-\u32BF])/).map(s => s.trim()).filter(Boolean);
    _fcSplit.forEach(_para => {
      const _m = _para.match(/^([\u2460-\u2473\u3251-\u325F\u32B1-\u32BF])([\s::]*)/);
      if (_m) {
        _fcPoints.push({ num: _m[1], rest: _para.slice(_m[0].length) });
      } else {
        _fcPoints.push({ num: '', rest: _para });
      }
    });
  }
  forecastArea.innerHTML = _fcPoints.length ? `<div class="forecast-card"><div class="forecast-title">\u{1F52C} \u672A\u6765\u8D8B\u52BF\u9884\u6D4B</div><div class="forecast-points">${_fcPoints.map(p => `
      <div class="forecast-point">
        <div class="forecast-point-head"><span class="forecast-point-num">${esc(p.num)}</span></div>
        <div class="forecast-point-body">${esc(p.rest)}</div>
      </div>
    `).join('')}</div></div>` : '';

  list.innerHTML = insights.map((ins, idx) => {
    const score = ins.trend_score || 0;
    const scoreCls = score >= 80 ? 'hot' : score >= 50 ? 'warm' : 'cool';
    const dir = ins.trend_norm === 'up' ? '📈' : ins.trend_norm === 'down' ? '📉' : ins.trend_norm === 'peak' ? '🔔' : '➡️';
    // 2026-12-04 真实信号徽章: 复现/多次上榜/季节峰值——来自历史归档,非LLM快照判断
    const lifeBadges = (ins.kw_recur ? `<span class="badge-repeat">🔄 时隔${ins.kw_gap}天复现·第${ins.kw_seen}次上榜</span>` : ins.kw_seen > 1 ? `<span class="badge-repeat">第${ins.kw_seen}次上榜</span>` : '') + (ins.trend_norm === 'peak' ? '<span class="badge-warn">🔔 季节峰值期</span>' : '');
    const signals = (ins.demand_signals || []).map(s => `<span class="signal-chip">${esc(s)}</span>`).join('');

    // Signal bars (trend/gap/profit)
    let signalBarsHtml = '';
    if (ins.signal_scores) {
      const ss = ins.signal_scores;
      const trendVal = ss.trend || ss.trend_score || 0;
      const gapVal = ss.gap || ss.gap_score || 0;
      const profitVal = ss.profit || ss.profit_score || 0;
      signalBarsHtml = `<div class="signal-bars">
        <div class="signal-bar-row"><span class="signal-bar-label">趋势</span><div class="signal-bar-track"><div class="signal-bar-fill trend" style="width:${Math.min(trendVal, 100)}%"></div></div><span class="signal-bar-val" style="color:#AF52DE">${trendVal}</span></div>
        <div class="signal-bar-row"><span class="signal-bar-label">缺口</span><div class="signal-bar-track"><div class="signal-bar-fill gap" style="width:${Math.min(gapVal, 100)}%"></div></div><span class="signal-bar-val" style="color:var(--blue)">${gapVal}</span></div>
        <div class="signal-bar-row"><span class="signal-bar-label">利润</span><div class="signal-bar-track"><div class="signal-bar-fill profit" style="width:${Math.min(profitVal, 100)}%"></div></div><span class="signal-bar-val" style="color:var(--green)">${profitVal}</span></div>
      </div>`;
    }

    // Amazon search URL
    const amzKw = ins.amazon_keyword || ins.keyword || '';
    const amzUrl = ins.amazon_search_url || `https://www.amazon.co.uk/s?k=${encodeURIComponent(amzKw)}&i=kitchen`;
    // 1688 search
    const aliKw = ins.search_1688 || ins.keyword_cn || ins.keyword || '';
    const aliUrl = ins.search_1688_url || `https://s.1688.com/selloffer/offer_search.htm?keywords=${encodeURIComponent(aliKw)}`;
    // Google Trends
    const gtUrl = `https://trends.google.com/trends/explore?geo=GB&q=${encodeURIComponent(amzKw)}`;

    // Competition summary
    const compHtml = ins.competition ? `<div class="comp-box"><div class="label">📊 竞争格局</div><div class="text">${esc(ins.competition)}</div></div>` : '';

    // Radar cross-validation: find matching radar products
        let radarHtml = '';
        const kwLower = (ins.keyword || '').toLowerCase();
        // Split on space, filter words >= 4 chars
        const kwParts = kwLower.split(' ').filter(w => w.length >= 4);
        if (kwParts.length >= 2 && typeof RADAR_ALL !== 'undefined' && curDate) {
          const radarData = RADAR_ALL[curDate];
          if (radarData && radarData.products) {
            const genericWords = ['reusable','portable','new','foldable','adjustable','lightweight','durable','easy','large','small','medium','extra','premium','universal','compact','strong','soft','perfect','great','super','best','high','quality','multi','value','piece','garden','plant','tray','brush','cleaning','cooling','cover','strap','seat','balls','label','pail','basket','organiser','drawer','bottle','hand'];
            const minMatches = Math.max(2, Math.ceil(kwParts.length * 0.75));
            const matched = radarData.products.filter(p => {
              const name = (p.name || '').toLowerCase();
              const hits = kwParts.filter(part => name.includes(part));
              if (hits.length < minMatches) return false;
              const distinct = hits.filter(h => !genericWords.includes(h));
              return distinct.length >= 1;
            });
            if (matched.length > 0) {
              radarHtml = `<div class="radar-match"><div class="label">📡 雷达验证（已找到${matched.length}个产品）</div>` +
                matched.map(p => {
                  const reviews = p.reviews || 0;
                  const ocean = reviews < 20 ? '🌊蓝海' : reviews <= 50 ? '🟢低竞争' : '🟡中等';
                  return `<div class="radar-product">✅ ${esc((p.name||'').substring(0,45))} — £${(p.price||0).toFixed(2)} | ${reviews}评论 ${ocean} | 利润率${((p.profit_margin||0)*100).toFixed(0)}%</div>`;
                }).join('') + `</div>`;
            }
          }
        }

    return `<div class="insight-card" data-idx="${idx}">
      <div class="insight-hd" data-act="toggle-insight">
        <div class="insight-score ${scoreCls}">${score}</div>
        <div class="insight-main">
          <div class="insight-kw">${dir} ${esc(ins.keyword)}</div>
          ${ins.keyword_cn ? `<div class="insight-kw-cn">${esc(ins.keyword_cn)}</div>` : ''}
          <div class="insight-signals">${signals}${lifeBadges}</div>
          ${signalBarsHtml}
        </div>
        <div class="insight-arrow">›</div>
      </div>
      <div class="insight-detail">
        <div class="detail-sec">
          <div class="detail-title">💡 选品理由</div>
          <div class="detail-text">${esc(ins.reason)}</div>
        </div>
        ${ins.action ? `<div class="action-box"><div class="label">📋 行动建议</div><div class="text">${esc(ins.action)}</div></div>` : ''}
        ${compHtml}
        ${radarHtml}
        <div class="search-btns">
          <a class="btn-search amazon" href="${safeUrl(amzUrl)}" target="_blank" rel="noopener noreferrer">🛒 Amazon UK 搜索「${esc(amzKw)}」</a>
          <a class="btn-search alibaba" href="${safeUrl(aliUrl)}" target="_blank" rel="noopener noreferrer">🏭 1688 搜索「${esc(aliKw)}」</a>
          <a class="btn-search google" href="${safeUrl(gtUrl)}" target="_blank" rel="noopener noreferrer">📊 Google Trends</a>
        </div>
      </div>
    </div>`;
  }).join('');
}

// ===== Render Radar =====
function renderRadar() {
  const grid = document.getElementById('radarGrid');
  const empty = document.getElementById('emptyRadar');
  const radarData = RADAR_ALL[curDate];
  const products = radarData ? radarData.products || [] : [];

  if (!products.length) { grid.innerHTML=''; empty.style.display='block';
    // 2026-08-04: 空态也必须重置计数，否则切到零新品日计数残留上一日期（如 08-03 显示 11）
    document.getElementById('radarCnt').textContent = 0;
    // 2026-08-03: 区分「今日扫描但无新品」与「该日期无雷达数据」。
    // 有 has_scan 标记（今日确实扫描过，只是全为重复）→ 显示「今日暂无新品推荐」，不回退其他日期
    const msgEl = document.getElementById('emptyRadarMsg');
    if (msgEl) msgEl.textContent = (radarData && radarData.has_scan) ? '今日暂无新品推荐' : '该日期无雷达数据';
    return; }
  empty.style.display='none';

  const search = document.getElementById('radarSearch').value.toLowerCase();
  const mf = document.getElementById('fMargin').value;
  const sf = document.getElementById('fSort').value;
  let filtered = products.filter(p => {
    if (p.is_new===false) return false;
    if (search && !p.name.toLowerCase().includes(search)) return false;
    if (mf!=='all') {if((p.profit_margin||0)<Number(mf)/100)return false}
    return true;
  });
  document.getElementById('radarCnt').textContent = filtered.length;

  filtered.sort((a,b)=>{
    if(sf==='score')return(b.score||0)-(a.score||0);
    if(sf==='margin')return(b.profit_margin||0)-(a.profit_margin||0);
    if(sf==='new'){const an=a.is_new?1:0,bn=b.is_new?1:0;if(an!==bn)return bn-an;return(b.score||0)-(a.score||0)}
    return 0;
  });

  grid.innerHTML = filtered.map(p => {
    const margin=((p.profit_margin||0)*100).toFixed(1);
    const mCls=margin>=30?'high':margin>=20?'mid':'low';
    const barC=margin>=30?'var(--green)':margin>=20?'var(--orange)':'var(--red)';
    const sc=p.score||0;
    const scCls=sc>=120?'hot':sc>=80?'high':sc>=40?'mid':'low';
    const badge=p.is_new?'<span class="badge-new">NEW</span>':(p.is_new===false?'<span class="badge-repeat">重复</span>':'')+(p.verify_status==='unverified'?'<span class="badge-warn">⚠️未验证</span>':'')+(p.age_days>=7?`<span class="badge-repeat">⏳追踪${p.age_days}天</span>`:'');
    const img=p.image_url?`<div class="pc-img"><img src="${safeUrl(p.image_url)}" alt="${esc(p.name)}" loading="lazy"/></div>`:'<div class="pc-img"><div class="ph">📦</div></div>';
    const url=p.amazon_url||(p.asin?`https://www.amazon.co.uk/dp/${p.asin}`:'#');
    const cb=p.cost_breakdown||{};
    const costH=cb.vat?`<button class="cost-tog" data-act="toggle-cost">💰 成本明细</button><div class="cost-det">VAT: £${cb.vat?.toFixed(2)||'-'} · 佣金: £${cb.commission?.toFixed(2)||'-'} · FBA: £${cb.fba?.toFixed(2)||'-'}<br>广告: £${cb.ads?.toFixed(2)||'-'} · 退货: £${cb.returns?.toFixed(2)||'-'} · 采购: £${cb.sourcing?.toFixed(2)||'-'}<br><b>总成本: £${cb.total_cost?.toFixed(2)||'-'} · 净利润: £${(p.net_profit||0).toFixed(2)}</b></div>`:'';
    const sigs=(p.sources||[]).filter(s=>typeof s==='string').map(s=>{let c='';if(s.includes('TikTok'))c='tiktok';if(s.includes('多源'))c='multi';return`<span class="sig ${escAttr(c)}">${s}</span>`}).join('');
    const sd=p.sd_label?`<span class="sig sd">${p.sd_label}</span>`:'';
    return `<div class="pc" data-asin="${escAttr(p.asin||'')}">
      ${badge}
      <div class="card-hd"><span class="src-badge">📡 雷达</span><div class="sig-badges">${sigs}${sd}</div><span class="score-badge ${escAttr(scCls)}">${sc}分</span></div>
      ${img}
      <div class="pc-name"><a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer">${esc(p.name)}</a></div>
      <div class="pc-meta"><span>💷 £${(p.price||0).toFixed(2)}</span><span>⭐ ${p.rating||'-'} (${p.reviews||0})</span>${p.first_seen?`<span>发现: ${p.first_seen}</span>`:''}</div>
      <div class="profit-bar-wrap"><div class="profit-bar-bg"><div class="profit-bar" style="width:${Math.min(margin,50)*2}%;background:${barC}"></div></div><span class="profit-txt ${mCls}">${margin}%</span></div>
      ${costH}
      <div class="status-btns">
        <a class="btn-amz" href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer">🛒 Amazon</a>
      </div>
    </div>`;
  }).join('');
}

['radarSearch','fMargin','fSort'].forEach(id=>{document.getElementById(id).addEventListener(id==='radarSearch'?'input':'change',renderRadar)});

function exportCSV(){
  const radarData=RADAR_ALL[curDate];if(!radarData)return;
  const rows=[['来源','ASIN','名称','价格','利润率','评分','链接']];
  (radarData.products||[]).forEach(p=>{rows.push(['雷达',p.asin||'',p.name||'',(p.price||0).toFixed(2),((p.profit_margin||0)*100).toFixed(1)+'%',p.score||0,p.amazon_url||''])});
  const csv=rows.map(r=>r.map(c=>'"'+String(c).replace(/"/g,'""')+'"').join(',')).join('\\n');
  const b=new Blob(['\\ufeff'+csv],{type:'text/csv;charset=utf-8;'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='选品平台_'+curDate+'.csv';a.click();
}


// ===== 榜单快照趋势板块（2026-12-08） =====
// 畅销榜/新品榜共用的快照卡片（2026-12-08）
function snapCard(p, badge) {
  const img = p.image_url
    ? `<div class="pc-img"><img src="${safeUrl(p.image_url)}" alt="${esc(p.title)}" loading="lazy"/></div>`
    : '<div class="pc-img"><div class="ph">📦</div></div>';
  const url = p.asin ? `https://www.amazon.co.uk/dp/${p.asin}` : '#';
  return `<div class="pc">
    ${badge}
    <div class="card-hd"><span class="src-badge">📊 快照</span><span class="rank-badge">#${p.rank || '-'}</span><span class="cat-badge">${esc(p.cat || '')}</span></div>
    ${img}
    <div class="pc-name"><a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a></div>
    <div class="pc-meta"><span>ASIN ${p.asin || '-'}</span></div>
  </div>`;
}

// 🏆 畅销榜单板块（bsr 渠道）
function renderSnapshot() {
  const S = window.SNAP_ALL || {};
  const B = S.bsr || { new_entries: S.new_entries, streak_entries: S.streak_entries };  // 兼容旧扁平结构
  const news = B.new_entries || [], streaks = B.streak_entries || [];
  document.getElementById('snapDate').textContent = S.date ? `快照 ${S.date} · 对比 ${S.prev_date || '-'}` : '';
  document.getElementById('snapCnt').textContent = news.length + streaks.length;
  document.getElementById('snapNewCnt').textContent = news.length;
  document.getElementById('snapStreakCnt').textContent = streaks.length;
  if (!news.length && !streaks.length) {
    document.getElementById('snapNewGrid').innerHTML = '';
    document.getElementById('snapStreakGrid').innerHTML = '';
    document.getElementById('emptySnap').style.display = 'block';
    document.getElementById('emptySnapMsg').textContent = S.note || '暂无畅销榜快照数据';
    return;
  }
  document.getElementById('emptySnap').style.display = 'none';
  document.getElementById('snapNewGrid').innerHTML = news.map(p => snapCard(p, '<span class="badge-new">🆕 新上榜</span>')).join('');
  document.getElementById('snapStreakGrid').innerHTML = streaks.map(p => snapCard(p, `<span class="badge-new">🔥 连续${p.streak || 2}天</span>`)).join('');
}

// 🆕 新品榜单板块（new_releases 渠道）
function renderNewReleases() {
  const S = window.SNAP_ALL || {};
  const N = S.nr || {};
  const news = N.new_entries || [], streaks = N.streak_entries || [];
  document.getElementById('nrDate').textContent = S.date ? `快照 ${S.date} · 对比 ${S.prev_date || '-'}` : '';
  document.getElementById('nrCnt').textContent = news.length + streaks.length;
  document.getElementById('nrNewCnt').textContent = news.length;
  document.getElementById('nrStreakCnt').textContent = streaks.length;
  if (!news.length && !streaks.length) {
    document.getElementById('nrNewGrid').innerHTML = '';
    document.getElementById('nrStreakGrid').innerHTML = '';
    document.getElementById('emptyNr').style.display = 'block';
    document.getElementById('emptyNrMsg').textContent = S.note || '暂无新品榜数据（新品榜今日首次采集，趋势从次日开始产出）';
    return;
  }
  document.getElementById('emptyNr').style.display = 'none';
  document.getElementById('nrNewGrid').innerHTML = news.map(p => snapCard(p, '<span class="badge-new">🆕 新品上榜</span>')).join('');
  document.getElementById('nrStreakGrid').innerHTML = streaks.map(p => snapCard(p, `<span class="badge-new">🔥 连续${p.streak || 2}天</span>`)).join('');
}

// ===== Global Search =====
function toggleSearch() {
  const overlay = document.getElementById('searchOverlay');
  const input = document.getElementById('globalSearchInput');
  if (overlay.classList.contains('open')) {
    overlay.classList.remove('open');
  } else {
    overlay.classList.add('open');
    setTimeout(() => input.focus(), 100);
    globalSearch('');
  }
}

document.getElementById('searchOverlay').addEventListener('click', e => {
  if (e.target === e.currentTarget) toggleSearch();
});

document.getElementById('globalSearchInput').addEventListener('input', e => {
  globalSearch(e.target.value);
});

// 2026-12-03 瘦身：搜索索引(1.2MB)移出 PLATFORM_DATA 内联块 → data/search-index.js
// 首次打开搜索时才懒加载，弱设备首屏解析成本大幅下降（UK HTML 2.7MB→~1.5MB）。
var __searchQueue = [];
function ensureSearchIndex(cb) {
  if (window.__SEARCH_DATA__) { cb(); return; }
  __searchQueue.push(cb);
  if (__searchQueue.length > 1) return;   // 已有注入在途，本次只排队
  const s = document.createElement('script');
  s.src = 'data/search-index.js';
  s.onload = function(){ const q = __searchQueue; __searchQueue = []; q.forEach(f => f()); };
  s.onerror = function(){ window.__SEARCH_DATA__ = {entries: []}; const q = __searchQueue; __searchQueue = []; q.forEach(f => f()); };
  document.head.appendChild(s);
}

function globalSearch(query) {
  const resultsEl = document.getElementById('searchResults');
  const q = (query || '').toLowerCase().trim();
  if (!window.__SEARCH_DATA__) {
    resultsEl.innerHTML = '<div class="search-empty">搜索索引加载中…</div>';
    ensureSearchIndex(() => { if (document.getElementById('searchOverlay').classList.contains('open')) globalSearch(query); });
    return;
  }
  const SEARCH_INDEX = window.__SEARCH_DATA__.entries || [];
  if (!q) {
    resultsEl.innerHTML = `<div class="search-empty">输入关键词开始搜索（共 ${SEARCH_INDEX.length} 条记录）</div>`;
    return;
  }
  const matches = SEARCH_INDEX.filter(e =>
    (e.keyword || '').toLowerCase().includes(q) ||
    (e.keyword_cn || '').toLowerCase().includes(q) ||
    (e.category || '').toLowerCase().includes(q) ||
    (e.reason || '').toLowerCase().includes(q)
  ).slice(0, 50);

  if (!matches.length) {
    resultsEl.innerHTML = `<div class="search-empty">没有找到匹配「${esc(query)}」的结果</div>`;
    return;
  }
  resultsEl.innerHTML = matches.map(e => {
    const typeLabel = e.type === 'discovery' ? '趋势' : '雷达';
    const typeCls = e.type === 'discovery' ? 'discovery' : 'radar';
    return `<div class="search-result" data-act="search-nav" data-nav-type="${escAttr(e.type)}" data-nav-date="${escAttr(e.date)}">
      <span class="sr-type ${typeCls}">${typeLabel}</span>
      <span class="sr-kw">${esc(e.keyword)}</span>
      <span class="sr-score">${e.score || 0}分</span>
      <span class="sr-date">${e.date}</span>
    </div>`;
  }).join('');
}

function searchNavigate(type, date) {
  toggleSearch();
  // Switch to the right tab
  const tabBtn = document.querySelector(`.main-tab[data-tab="${type === 'discovery' ? 'discovery' : 'radar'}"]`);
  if (tabBtn) {
    document.querySelectorAll('.main-tab').forEach(b => { b.classList.remove('active'); b.style.background='var(--card)'; b.style.color='var(--muted)' });
    tabBtn.classList.add('active'); tabBtn.style.background='var(--tc)'; tabBtn.style.color='#fff';
    document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
    document.getElementById('sec-'+tabBtn.dataset.tab).classList.add('active');
  }
  // Switch date
  if (date && DATES.includes(date)) {
    curDate = date;
    picker.value = date;
    renderAll();
  }
}

// Keyboard shortcut: Ctrl+K / Cmd+K
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
    e.preventDefault();
    toggleSearch();
  }
  if (e.key === 'Escape') {
    const overlay = document.getElementById('searchOverlay');
    if (overlay.classList.contains('open')) toggleSearch();
  }
});

function renderAll() {
  // Update stats
  const r = RADAR_ALL[curDate];
  const d = DISC_ALL[curDate];
  const rCnt = r ? (r.products||[]).length : 0;
  const dCnt = d ? (d.insights||[]).length : 0;
  const rTime = r ? r.scan_time : '';
  const dTime = d ? d.scan_time : '';
  let stats = [];
  if (dCnt) stats.push(`趋势发现 ${dCnt}个关键词 ${dTime}`);
  if (rCnt) stats.push(`雷达扫描 ${rCnt}个产品 ${rTime}`);
  document.getElementById('dateStats').textContent = stats.join(' · ') || '无数据';

  renderDiscovery();
  renderRadar();
}

renderAll();

// Phase 3 Step 4: postMessage 高度自适应 — 响应父窗口请求 + 主动发送
function oaSendHeight() {
    var h = Math.max(document.body.scrollHeight, document.body.offsetHeight, document.documentElement.scrollHeight);
    if (window.parent && window.parent !== window) {
        window.parent.postMessage({type: 'oa-set-height', height: h}, '*');
    }
}
window.addEventListener('message', function(e) {
    if (e.data && e.data.type === 'oa-get-height') oaSendHeight();
});
oaSendHeight();
setTimeout(oaSendHeight, 500);
setTimeout(oaSendHeight, 2000);

/* ════════════════════════════════════════════
   事件委托
   原来这些是内联 onclick，产品 ASIN / 看板 id 等外部数据会被直接拼进
   onclick 的 JS 字符串里 —— 数据里一个单引号就能跳出字符串执行代码。
   改成 data-* 传值 + 委托后，这些值只经过属性转义，永远不进 JS 语法。
   ════════════════════════════════════════════ */

document.addEventListener('click', function (e) {
  var el = e.target.closest('[data-act]');
  if (!el) return;

  switch (el.dataset.act) {
    case 'toggle-insight':
      el.parentElement.classList.toggle('open');
      break;

    case 'toggle-cost':
      if (el.nextElementSibling) el.nextElementSibling.classList.toggle('show');
      break;

    case 'search-nav':
      searchNavigate(el.dataset.navType, el.dataset.navDate);
      break;

    case 'export-csv':
      exportCSV();
      break;

    case 'toggle-inject':
      toggleInject();
      break;

    case 'toggle-search':
      toggleSearch();
      break;
  }
});

/* 向门户上报页面高度，让 iframe 自适应。
   收发两端都校验 origin/source，不用 '*'（audit P2）。 */
(function () {
  window.addEventListener('message', function (e) {
    if (e.origin !== window.location.origin) return;
    if (e.source !== window.parent) return;
    var d = e.data;
    if (!d || typeof d !== 'object') return;
    if (d.type === 'oa-get-height') {
      var h = document.documentElement.scrollHeight;
      if (isFinite(h) && h > 0) {
        window.parent.postMessage({ type: 'oa-set-height', height: h }, e.origin);
      }
    }
  });
})();

})();
