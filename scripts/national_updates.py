"""Bounded shared-source adapters for the staged service, disabled by default.

No experimental runner imports, raw archives, search accounts or database writes.
"""
import concurrent.futures as futures
import hashlib,json,re,threading,time,urllib.request,urllib.robotparser,gzip,io
from datetime import datetime,timezone,timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from .collect import configured_cities
from .source_calendar import parse_listing
from .specialist_split import split_expo
from .business_service import validate,build

ROOT=Path(__file__).resolve().parents[1]
UA='HotspotPulse/RC-national public source review'

class Text(HTMLParser):
    def __init__(self):super().__init__();self.skip=0;self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in {'script','style'}:self.skip+=1
        if tag in {'div','p','li','tr','br','h1','h2','a'} and not self.skip:self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in {'script','style'}:self.skip=max(0,self.skip-1)
        if tag in {'div','p','li','tr','a'} and not self.skip:self.parts.append('\n')
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)

class Reader:
    def __init__(self,config):self.config=config;self.locks={};self.guard=threading.Lock();self.last={};self.robots={};self.checks=[]
    def fetch(self,url,robot=False):
        p=urlsplit(url)
        if p.scheme!='https' or p.username or p.password:raise ValueError('public_https_only')
        with self.guard:lock=self.locks.setdefault(p.netloc,threading.RLock())
        with lock:
            if not robot:
                origin=p.scheme+'://'+p.netloc
                if origin not in self.robots:
                    try:
                        body=self.fetch(origin+'/robots.txt',True);rp=urllib.robotparser.RobotFileParser();rp.parse(body.splitlines());self.robots[origin]=rp
                    except Exception as e:
                        if getattr(e,'code',None)==404:rp=urllib.robotparser.RobotFileParser();rp.parse([]);self.robots[origin]=rp
                        else:self.robots[origin]=None
                if self.robots[origin] is None or not self.robots[origin].can_fetch(UA,url):raise ValueError('robots_or_host_unavailable')
            time.sleep(max(0,self.config['host_interval_seconds']-(time.monotonic()-self.last.get(p.netloc,0))))
            self.last[p.netloc]=time.monotonic();record={'url':url,'checked_at':datetime.now(timezone.utc).isoformat(),'role':'robots' if robot else 'source'}
            try:
                with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':UA,'Cache-Control':'no-cache'}),timeout=self.config['timeout_seconds']) as response:
                    raw=response.read(self.config['max_response_bytes']+1);record['http_status']=response.status;encoding=response.headers.get_content_charset()
                if len(raw)>self.config['max_response_bytes']:raise ValueError('response_limit')
                record.update(sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
                if raw.startswith(b'\x1f\x8b'):
                    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:raw=stream.read(self.config['max_response_bytes']+1)
                    if len(raw)>self.config['max_response_bytes']:raise ValueError('decoded_response_limit')
                if not encoding:
                    m=re.search(br'charset=["\s]*([\w-]+)',raw[:4096],re.I);encoding=m[1].decode() if m else 'utf-8'
                text=raw.decode(encoding,errors='replace')
                if re.search('访问验证|请输入验证码|Access Denied|Just a moment',text[:10000],re.I):raise ValueError('access_challenge')
                record.update(status='ok',decoded_bytes=len(raw));return text
            except Exception as e:record.update(status='failed',error_type=type(e).__name__,http_status=getattr(e,'code',record.get('http_status')));raise
            finally:self.checks.append(record)

def identity_key(row):return row.get('city_name'),re.sub(r'[\W_]+','',row['event_name']).lower()

def priority(row):
    if re.search('套票|赛季',row['event_name']):return False
    return row['event_type'] in {'sports','exhibition'} or bool(re.search('体育馆|体育场|奥体|竞技中心|会展中心|博览中心',row.get('venue_name','')))

def parse_exam_document(text,url,stamp):
    m=re.search(r'(20\d{2})年全国硕士研究生招生初试时间为(20\d{2})年(\d+)月(\d+)日至(\d+)日',text)
    if not m:raise ValueError('exam_date_assertion_missing')
    from datetime import date
    start=date(int(m[2]),int(m[3]),int(m[4])).isoformat();end=date(int(m[2]),int(m[3]),int(m[5])).isoformat()
    name=m[1]+'年全国硕士研究生招生考试初试'
    return [validate(dict(event_id='national_exam_'+m[1],event_name=name,event_type='exam',scope_level='national',start_at=start,end_at=end,source_url=url,short_evidence=[m[0]],observed_at=stamp,observation_type='observed',discovery_lane='automatic_shared_exam'))]

def parse_education_document(text,url,stamp):
    from datetime import date
    rows=[];text=re.sub(r'\s+','',text)
    labels='广州|深圳|珠海|汕头|佛山|韶关|河源|梅州|惠州|汕尾|东莞|中山|江门|阳江|湛江|茂名|肇庆|清远|潮州|揭阳|云浮'
    for city in ['广州','深圳','珠海']:
        m=re.search(city+r'义务教育阶段[：:]?(.*?)(?=(?:'+labels+r')义务教育阶段|\Z)',text,re.S)
        if not m:continue
        for stage,block in [('义务教育',re.split('普通高中阶段',m[1])[0]),('高中',m[1].split('普通高中阶段',1)[-1] if '普通高中阶段' in m[1] else '')]:
            for match in re.finditer(r'(寒假|暑假)开始时间[：:]\s*(20\d{2})年(\d+)月(\d+)日',block):
                day=date(int(match[2]),int(match[3]),int(match[4])).isoformat();name=city+stage+match[2]+match[1]+'开始日'
                r=dict(event_id='edu_'+hashlib.sha256((city+stage+match[2]+match[1]).encode()).hexdigest()[:16],event_name=name,event_type='holiday',scope_level='origin_market',city_name=city+'市',start_at=day,end_at=day,source_url=url,short_evidence=[match[0]],observed_at=stamp,observation_type='observed',discovery_lane='automatic_shared_education')
                rows.append(validate(r))
    if len(rows)!=12 or len({r['event_id'] for r in rows})!=12 or any(sum(r['city_name']==city+'市' for r in rows)!=4 for city in ['广州','深圳','珠海']):raise ValueError('education_sections_incomplete_or_ambiguous')
    return rows

def collect(now=None,config=None,transport=None,previous=None):
    config=config or json.loads((ROOT/'config/national-updates.json').read_text(encoding='utf-8'))
    now=now or datetime.now(timezone.utc);today=now.astimezone(timezone(timedelta(hours=8))).date();stamp=now.isoformat()
    reader=Reader(config);fetch=transport or reader.fetch;cities=configured_cities();rows=[];reports=[]
    try:
        url=config['exhibition_url'];body=fetch(url);parser=Text();parser.feed(body);text=''.join(parser.parts)
        parsed=split_expo(text,cities,url,stamp)
        if not parsed:raise ValueError('exhibition_layout_or_empty_not_accepted')
        rows.extend(r for r in parsed if r['end_at']>=today.isoformat() and r['start_at']<=(today+timedelta(days=365)).isoformat())
        reports.append({'source':'shared_exhibition_plan','url':url,'status':'ok','rows':len(parsed),'scope':'listed_cards_only_no_pagination_claim'})
    except Exception as e:reports.append({'source':'shared_exhibition_plan','status':'failed','error_type':type(e).__name__,'reason':str(e) if isinstance(e,ValueError) else 'request_failed'})
    for source,url,parser_fn in [('national_exam_assertion','https://yz.chsi.com.cn/kyzx/jybzc/202609/20260924/2293971512.html',parse_exam_document),('shared_education_calendar','https://static.nfnews.com/content/202608/17/c12730124.html',parse_education_document)]:
        try:
            body=fetch(url);parser=Text();parser.feed(body);parsed=parser_fn(''.join(parser.parts),url,stamp)
            rows.extend(r for r in parsed if r['end_at']>=today.isoformat() and r['start_at']<=(today+timedelta(days=365)).isoformat())
            reports.append({'source':source,'url':url,'status':'ok','rows':len(parsed),'capability':'existing_announcement_recheck_not_next_year_document_discovery'})
        except Exception as e:reports.append({'source':source,'url':url,'status':'failed','error_type':type(e).__name__,'reason':str(e) if isinstance(e,ValueError) else 'request_failed'})
    city_routes=json.loads((ROOT/'config/source-calendars.json').read_text(encoding='utf-8'))['data']
    def ticket(route):
        city=next(c for c in cities if c['city_name']==route['city_name']);found=[];pages=[];fingerprints=set()
        for page in range(1,config['ticket_pages_per_city']+1):
            url='https://www.showstart.com/event/list?cityCode='+str(route['city_code'])+'&pageNo='+str(page)+'&pageSize=20'
            try:
                parsed=parse_listing(fetch(url),city,url,stamp,today,include_status_changes=True,horizon_days=365)
                fingerprint=tuple(r['event_id'] for r in parsed)
                if fingerprint in fingerprints:pages.append({'url':url,'status':'repeated_page'});break
                fingerprints.add(fingerprint);pages.append({'url':url,'status':'ok','dated_cards':len(parsed)})
                for r in parsed:
                    if not priority(r) or (r['end_at']<today.isoformat() and r['event_status'] not in {'cancelled','postponed'}):continue
                    draft={k:r[k] for k in ['event_id','event_name','event_type','city_name','venue_name','start_at','end_at','sessions']}
                    if r['event_type'] in {'exhibition','sports'}:draft['event_name']+='（票务所列开始日，结束日期待复核）'
                    draft.update(scope_level='city',source_url=url,short_evidence=[r['date_evidence'][0]['quote'],r['date_evidence'][0]['city_quote']],observed_at=stamp,observation_type=r['event_status'] if r['event_status'] in {'cancelled','postponed'} else 'observed',discovery_lane='automatic_shared_ticketing')
                    found.append(validate(draft))
                if not parsed:break
            except Exception as e:pages.append({'url':url,'status':'failed','error_type':type(e).__name__,'http_status':getattr(e,'code',None),'reason':str(e) if isinstance(e,ValueError) else 'request_failed'});break
        return found,{'source':'shared_ticketing','city':city['city_name'],'status':'partial' if any(p['status']=='failed' for p in pages) else 'ok','pages':pages,'coverage':'bounded_pages_not_complete'}
    with futures.ThreadPoolExecutor(max_workers=config['workers']) as pool:
        for found,report in pool.map(ticket,city_routes):rows.extend(found);reports.append(report)
    # Match previous accepted names/cities before creating an identity; date edits
    # retain IDs and are held by business_service rather than creating events.
    known={identity_key(r):r['event_id'] for r in (previous or {}).get('events',{}).values()};unique={};rejected=0
    for row in rows:
        row['event_id']=config.get('identity_links',{}).get(row['event_id'],row['event_id'])
        if identity_key(row) in known:row['event_id']=known[identity_key(row)]
        try:validate(row);unique[row['event_id']]=row
        except (ValueError,TypeError,KeyError):rejected+=1
    return list(unique.values()),{'attempted_at':stamp,'sources':reports,'requests':reader.checks,'candidate_rows':len(unique),'rejected_rows':rejected,'paid_calls':0,'search_calls':0,'all_sources_ok':all(r['status']=='ok' for r in reports),'failure_policy':'retain_previous_state','long_term_stability':'not_claimed'}

def refresh(api,now=None,config=None,collector=None):
    config=config or json.loads((ROOT/'config/national-updates.json').read_text(encoding='utf-8'))
    if not config['enabled']:return {'enabled':False,'attempted':False}
    now=now or datetime.now(timezone.utc);state=api.parent/'business/state.json';previous=json.loads(state.read_text(encoding='utf-8')) if state.exists() else {}
    try:
        rows,report=(collector or collect)(now=now,config=config,previous=previous)
        # Validate the complete batch before touching a last-good business state.
        for row in rows:validate(row)
        result=build(api,now,imports=rows,bootstrap=True)
        report.update(enabled=True,attempted=True,new_identities=len(set(result['state']['events'])-set(previous.get('events',{}))),reobserved_identities=sum(r['event_id'] in previous.get('events',{}) for r in rows),event_count=result['status']['event_count'])
    except Exception as e:
        report={'enabled':True,'attempted':True,'all_sources_ok':False,'error_type':type(e).__name__,'failure_policy':'retained_business_state','attempted_at':now.isoformat()}
    target=api.parent/'business/national-status.json';target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for name in ['focus','calendar','intelligence','changes','status']:
        file=target.parent/(name+'.json')
        if file.exists():
            payload=json.loads(file.read_text(encoding='utf-8'))
            payload['meta']['national_updates']={k:report.get(k) for k in ['attempted_at','all_sources_ok','candidate_rows','new_identities','reobserved_identities','failure_policy']}
            if not report.get('all_sources_ok'):payload['meta']['gaps'].append('全国共享来源本轮部分失败；保留旧记录，详见national-status.json。')
            file.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return report
