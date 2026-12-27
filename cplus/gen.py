from pathlib import Path as P
import json,re,html,urllib.parse,math
D=P(__file__).resolve().parent
J=lambda f:json.loads(f.read_text())
def img(u):return u if re.fullmatch(r'https://(?:m.media-amazon|images-(?:eu|fe|na).ssl-images-amazon)\.com/images/[A-Za-z0-9_/.+,%~-]+',u or '') else ''
def collect(r,snap):
 from cplus import review as v
 import festival_engine as fe
 k=v.SITE; files=sorted(f for f in (r/'data/channels').glob('*.json') if re.fullmatch(r'\d{4}-\d\d-\d\d_\d{4}',f.stem));days=sorted({f.stem[:10] for f in files})[-3:];a={};flags=[];gap=False;names=J(D/'names.json')
 for day in days:
  raw={f.stem:J(f)['products'] for f in files if f.stem.startswith(day)};gap|=len(raw)!=2
  for e in v.evaluate(r,day)['events']:
   x=next(x for x in raw[e['batch']] if x['asin']==e['asin']);asin=e['asin'];flags.append(x.get('is_new'));price=x.get('price');name=x['name'];cn=names.get(k+asin);n=v.pack_count(name)
   if not re.fullmatch('[A-Z0-9]{10}',asin) or not v.positive(price):gap=True;continue
   risk=''
   for rx,reason in [(r'\bled\b|lichter|leuchte|batterie|灯串|电子蜡烛|electric|battery|usb|lights?\b','灯具或带电风险'),('玻璃|glass|刃|捕鼠夹|鼻烟|暖足|发热|保暖鞋垫','材质或品类风险'),('hair\s*(?:shampoo|conditioner|oil|mask|serum|spray|treatment|cream|gel|wax|growth|loss|removal|dryer|straightener|curler|clipper|trimmer|dye|vitamin)|shampoo|beauty|makeup|conditioner|lotion|liquid|paste|护肤|膏体|液体|化妆包','个护或形态关键词待查')]:
    if re.search(rx,name+' '+(cn or ''),re.I):risk=reason;break
   g='D' if risk else e['grade'];tip='暂不开发：'+(risk or e['reasons'][0]) if g=='D' else ('仅观察，' if g=='C' else '')+('核整包重量、件数与包装厚度，再按件比价。' if n>1 else '先核实包装尺寸和整包重量，再核对同规格竞品。')
   if g!='D' and re.search('christmas|weihnacht',name,re.I):tip='先核下一季开发窗口，不用往季数据直接下单。'
   num=lambda z:z if type(z) in (float,int) and math.isfinite(z) and z>0 else None
   a[asin]=dict(k=k,a=asin,name=name,cn=html.escape((cn[:15]+'…') if cn and len(cn)>16 else (cn or name[:48]))+(' · '+str(n)+' 件装' if n>1 else ''),kw=urllib.parse.quote(cn or name[:48],safe='',encoding='gbk',errors='replace'),grade=g,tip=html.escape(tip),batch=e['batch'],price=price,n=n,rating=num(x.get('rating')),reviews=num(x.get('reviews')),matched_keyword=x.get('matched_keyword'),img=img(x.get('image_url')))
 disc=sorted((r/'data/discovery').glob('????-??-??.json'));tr=J(disc[-1])['insights'] if disc else [];events=sorted([dict(name=x['name'],date=x['date']) for x in fe.load_festivals() if re.fullmatch(r'\d{4}-\d\d-\d\d',x.get('date',''))],key=lambda x:x['date']);meta=dict(gaps=gap or None in flags,events=events,day=disc[-1].stem if disc else '待更新',trends=[dict(cn=x.get('keyword_cn') or x.get('keyword'),kw=x.get('amazon_keyword') or x.get('keyword') or '') for x in tr],snap=snap.get('date') or '待更新')
 for z in ['bsr','nr']:
  meta[z]=[dict(asin=x['asin'],title=x.get('title') or x['asin'],rank=x.get('rank'),cat=x.get('cat',''),image_url=img(x.get('image_url')))for x in (snap.get(z) or {}).get('new_entries',[]) if re.fullmatch('[A-Z0-9]{10}',x.get('asin',''))]
 return dict(site=k,rows=sorted(a.values(),key=lambda x:(x['grade'], -int(x['batch'].replace('-','').replace('_','')))),stats=[days,len(flags),flags.count(True),flags.count(False),len(a)],meta=meta)
def page(parts,news):
 t=(D/'desk.html').read_text();payload={x['site']:x['meta'] for x in parts};payload['news']=news
 for token,val in [('__ROWS__',[r for x in parts for r in x['rows']]),('__STATS__',{x['site']:x['stats']for x in parts}),('__MORE__',payload)]:t=t.replace(token,json.dumps(val,ensure_ascii=False,allow_nan=False).replace('<',r'\u003c'))
 return t
def build(r,snap):
 part=collect(r,snap);p=r/'output/cplus.html';p.write_text(page([part],dict(at='请联网读取最新资讯',items=[],policy=[])));return part
