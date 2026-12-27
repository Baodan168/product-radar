"""Read-only classification of scan results."""
import datetime as dt
import json, re, math, hashlib, os
from pathlib import Path
from collections import defaultdict
SITE='UK'
FX={'UK':'GBP','AU':'AUD','DE':'EUR'}
IP=r'\b(?:FIFA|Harry Potter|Disney|Pokémon|Marvel|Demon Hunters|officially licensed|LEGO)\b'
RED=r'\b(?:shampoo|conditioner|hair\s*(?:shampoo|conditioner|oil|mask|serum|spray|treatment|cream|gel|wax|growth|loss|removal|dryer|straightener|curler|clipper|trimmer|dye|vitamin)|body care|cosmetics?|cream|beauty|makeup|skincare|lotion|paste|liquid|lamp|lights?|washing machine|battery|electric|USB|Bluetooth|Leuchte|Lampe|Waschmaschine|Flüssigkeit|Haarpflege)\b|液体|膏体|洗发|护肤|洗衣机|灯具|带电'
STORE=r'(?<![0-9])[0-9]{3,4}(?=店)'
ORDER=r'首批|试单|下单\s*\d|备货\s*\d|采购\s*\d|补货\s*\d|海运发货'
def norm(s):return ' '.join((s or '').casefold().split())
def oid(x):return SITE+'-'+hashlib.sha256(norm(x.get('amazon_keyword') or x.get('keyword')).encode()).hexdigest()[:16]
def issues(x):
    text=' '.join(str(x.get(k,'')) for k in ('keyword','keyword_cn','amazon_keyword','search_1688','action','name','category'))
    risks=[]
    for pattern,label in [(STORE,'店号污染'),(IP,'IP待查'),(RED,'禁选风险'),(ORDER,'越级采购')]:
        if re.search(pattern,text,re.I):risks.append(label)
    if x.get('site',SITE)!=SITE:risks.append('错站')
    return risks

def guard(doc):
    errors=[]
    if doc.get('site')!=SITE:errors.append('site')
    seen=set()
    for x in doc['insights']:
        key=oid(x);errs=issues(x)
        if key in seen:errs.append('重复机会')
        seen.add(key)
        if x.get('signal_scores',{}).get('recommendation') not in ('watch','pass') or 'recommendation' in x:errs.append('非观察枚举')
        if x.get('action') not in ('核实同规格竞品','补包装证据','核价','仅观察','排除'):errs.append('非标准动作')
        if not isinstance(x.get('evidence_refs'),list) or not x.get('evidence_refs') or not all(isinstance(z,str) and z.startswith('https://') for z in x['evidence_refs']):errs.append('缺来源')
        errors.extend(key+':'+e for e in errs)
    if re.search(STORE+'|'+ORDER,json.dumps(doc,ensure_ascii=False)):errors.append('含店号或采购指令')
    return errors

def positive(x):return type(x) in (int,float) and math.isfinite(x) and x>0



def pack_count(name):
    counts = re.findall(r'(?<![\d.])(\d{1,5})\s*-?\s*(?:packs?|pieces?|pcs?|sets?|stück)(?![a-z])|(?<![\d.])(\d{1,5})\s*(?:件|片|个|枚|套|只|张|对)|\b(?:pack|set) of (\d{1,5})\b',name,re.I)
    return max((int(a or b or c) for a,b,c in counts),default=0)


def explore(price):
    return positive(price) and any(site==SITE and lo<=price<=hi for site,lo,hi in [('UK',4.99,5.98),('AU',7.99,8.98)])

def assess(x,day,config,record):
    from cplus.filters import is_forbidden
    asin=x['asin'];errors=issues(x);todo=[];interval=None
    blocked=is_forbidden(x['name'],x.get('category',''))
    if (blocked[0] if isinstance(blocked,tuple) else blocked):errors.append('站点过滤')
    proof=x.get('package_check') or {};dims=proof.get('package_cm') or [];weight=proof.get('weight_g')
    limits=config['max_package_dimensions'];caps=[min(limits[a],b) for a,b in zip(('l_cm','w_cm','h_cm'),(30,21,6))]
    if weight is not None and positive(weight) and weight>min(200,config['max_weight_g']):errors.append('超重')
    valid_dims=proof.get('source')=='Package Dimensions' and len(dims)==3 and all(map(positive,dims))
    if valid_dims and any(a>b for a,b in zip(sorted(dims,reverse=True),caps)):errors.append('包装超限')
    if not (valid_dims and positive(weight) and proof.get('asin')==asin and proof.get('checked') in (day,(dt.date.fromisoformat(day)-dt.timedelta(days=1)).isoformat()) and x.get('verify_status')=='verified'):todo.append('补包装或重量')
    if not positive(x.get('rating')):todo.append('补评分')
    elif x['rating']<config['min_rating']:errors.append('低评分')
    if x.get('reviews') is None or x['reviews']>config['max_reviews']:todo.append('核竞争')
    if record.get('site')!=SITE or record.get('asin')!=asin or record.get('date')!=day or record.get('currency')!=FX[SITE]:record={}
    if record.get('pack_confirmed') is not True:todo.append('确认整包规格')
    if not all(record.get(f) for f in ['category_ref','ip_clear_ref','window_ref','difference']):todo.append('核类目、授权、窗口和差异')
    if record.get('ip_risk') or record.get('window_missed'):errors.append('风险或过季')
    peers={p['asin']:p for p in record.get('peers',[]) if p.get('site')==SITE and p.get('same_spec') is True and p.get('ref') and re.fullmatch('[A-Z0-9]{10}',p.get('asin','')) and positive(p.get('sales30')) and positive(p.get('unit_price'))}
    share=record.get('top3_share');trend=record.get('trend')
    if len(peers)<2 or not any(p['sales30']>=50 for p in peers.values()) or share is None or not positive(share) or share>=.8 or trend not in ('stable','rising') or not record.get('demand_ref'):todo.append('核同款销量、趋势及集中度')
    cost=record.get('cost',{}); price=x.get('price');pack=record.get('units')
    low = explore(price)
    count = pack_count(x['name'])
    multi = count >= 5 or (pack is not None and positive(pack) and pack >= 5)
    if low or multi:
        if not valid_dims or not positive(weight) or proof.get('weight_source')!='package':
            todo.insert(0,'核整包重量及包装尺寸')
        if multi and count and count != pack:
            todo.append('核整包件数')
    if not positive(price) or (not low and not config['price_range']['min']<=price<=config['price_range']['max']):errors.append('价格带')
    if peers and type(pack)==int and positive(pack) and positive(price):
        price=min(price,min(p['unit_price'] for p in peers.values())*pack)
        if not low and price<config['price_range']['min']:todo.append('竞品锚价低于价格带')
    else:todo.append('核包装件数与竞品单价')
    fields=['commission'] if SITE=='AU' else ['commission','vat','ads','returns']
    if (positive(price) and positive(pack) and record.get('quote_ref') and record.get('fee_ref') and positive(cost.get('fba')) and positive(cost.get('low')) and positive(cost.get('high')) and cost['high']>=cost['low'] and all(type(cost.get(f)) in (int,float) and 0<=cost[f]<1 for f in fields) and cost['commission']>0):
        # Quote is per sellable pack, in local currency, not per piece.
        interval=[1-sum(cost[f] for f in fields)-(cost['fba']+cost[f])/price for f in ('high','low')]
        if interval[1]<.2-1e-9:errors.append('利润不足')
        elif interval[0]<.2-1e-9:todo.append('核价压成本')
    else:todo.append('补整包报价与实际费档')
    grade='D' if errors else 'C' if SITE=='AU' or not record and not x.get('matched_keyword') else 'B' if todo else 'A'
    if low:
        # Discovery is not qualification: require actual whole-pack costs.
        ready = (interval and interval[0] >= .2-1e-9 and not errors and not todo
                 and record.get('cost_basis')=='confirmed' and price >= {'UK':4.99,'AU':7.99}[SITE])
        grade = 'D' if errors else ('B' if ready and SITE=='UK' else 'C')
        todo.insert(0,'低价复核' if ready else '低价观察，补整包证据与保守利润')
    if multi and not errors and grade=='B' and (not interval or interval[0]<.2-1e-9):
        grade='C'
    if grade=='A' and (not re.fullmatch('[A-Z0-9]{10}',asin or '') or record.get('cost_basis') in ('historical','estimate')):
        grade='C'
    return dict(asin=asin,grade=grade,low_price=low,multipack=multi,reasons=errors+todo,margin=interval,action={'A':'优先核样','B':todo[0] if todo else '核价','C':'仅观察','D':'排除'}[grade])

def limit(rows):
    best=sorted((r for r in rows if r['grade']=='A'),key=lambda r:(-r['margin'][0],r['asin']))
    for r in best[3:]:r.update(grade='B',action='候补',reasons=['每日上限'])
    return rows


def evaluate(root,day,records=None,include_review=False):
    cfg=json.loads((root/'config.json').read_text());records=records or {}
    paths=sorted((root/'data/channels').glob(day+'_????.json'))
    paths=[f for f in paths if re.fullmatch(r'\d{4}-\d\d-\d\d_[0-2]\d[0-5]\d',f.stem)]
    trends=[];rows={};events=[];index=defaultdict(list)
    for lag in range(7):
        date=str(dt.date.fromisoformat(day)-dt.timedelta(days=lag))
        path=root/'data/discovery'/(date+'.json')
        if not path.exists():continue
        doc=json.loads(path.read_text());stamp=doc.get('updated_at') or ''
        try:
            d=dt.datetime.fromisoformat(stamp.replace('Z','+00:00'))
            if not d.tzinfo:raise ValueError()
            stamp=d.astimezone(dt.timezone(dt.timedelta(hours=8))).strftime('%Y-%m-%d_%H%M')
        except ValueError:stamp='unknown'
        for x in doc['insights']:
            ident=oid(x);flags=issues(x)
            if not lag:trends.append(dict(id=ident,keyword=x['keyword'],flags=flags,action='排除' if 'IP待查' in flags or '禁选风险' in flags else '仅观察',recommendation='watch'))
            if stamp.startswith(date) and doc.get('site',SITE)==SITE and not set(flags).intersection({'禁选风险','IP待查','错站'}):
                index[norm(x.get('amazon_keyword') or x['keyword'])].append((stamp,ident))
    for f in paths:
        a=json.loads(f.read_text())
        if a['scan_date']!=day:raise ValueError(f.name)
        for x in a['products']:
            asin=x['asin'];res=assess(x,day,cfg,records.get(asin,{}))
            matches=[i for t,i in index[norm(x.get('matched_keyword'))] if t<f.stem]
            res.update(opportunity=matches[0] if matches else None,batch=f.stem,is_new=x.get('is_new'),review_only=x.get('review_only',False),name=x['name'])
            events.append(res.copy())
            if asin not in rows or res['grade']>=rows[asin]['grade']:rows[asin]=res
    unique=limit(list(rows.values()))
    for e in events:
        e.update({key:rows[e['asin']][key] for key in ('grade','action','reasons','margin')})
    return dict(date=day,site=SITE,batches=len(paths),trends=trends,events=events,unique=unique)

