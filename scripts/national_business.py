"""Bounded, opt-in national coverage review. Never scheduled or written to site/."""
import argparse
import concurrent.futures as futures
import hashlib
import json
import re
import shutil
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from . import collect
from .phase3_discovery import Reader, crawl_source, extract_article
from .business_service import build, validate, FIELDS
from .phase3_public_evidence import redact

ROOT=Path(__file__).resolve().parents[1]
TOPICS={t['key']:t['terms'] for t in collect.FEED_TOPICS if t['key']!='festival'}
TOPICS['market_signal']=['官宣','加场','售罄','应援','漫展','电竞']

def key(row):
    return (row.get('city_name'),re.sub(r'[\W_]+','',row['event_name']).lower(),row.get('start_at'))

def export(row, now):
    draft={k:v for k,v in row.items() if k in FIELDS}
    draft.update(observed_at=now,observation_type='observed')
    if draft.get('scope_level') in {'national','province','origin_market'}:
        draft.pop('city_name',None)
    if row.get('date_evidence') and row.get('start_at'):
        quotes=[e['quote'] for e in row['date_evidence'] if e.get('parsed',{}).get('start_at')==row.get('start_at')]
    else: quotes=row.get('short_evidence',[])
    draft['short_evidence']=[redact(q)[0][:160] for q in quotes][:3]
    return validate(draft)

def query_tasks(cities,today):
    # City names and topics only: holdout artists and URLs never enter here.
    for city in cities:
        for topic,terms in TOPICS.items():
            q=city['aliases'][0]+' ('+' OR '.join(terms[:6])+') after:'+(today-timedelta(days=30)).isoformat()
            yield {'city_name':city['city_name'],'topic':topic,'query':q,'url':'https://news.google.com/rss/search?'+urllib.parse.urlencode({'q':q,'hl':'zh-CN','gl':'CN','ceid':'CN:zh-Hans'})}

def run(output,as_of,workers=4):
    out=output.resolve()
    if not out.is_relative_to(ROOT/'review') or out==ROOT/'review':raise ValueError('isolated_review_output_required')
    out.mkdir(parents=True,exist_ok=True)
    now=datetime.now(timezone.utc).isoformat();started=time.monotonic()
    cities=collect.configured_cities();tasks=list(query_tasks(cities,as_of))
    reader=Reader(out/'private',interval=1)
    routes=[];leads=[];raw=[];rejections=Counter()
    def search(task):
        start=time.monotonic()
        try:
            req=urllib.request.Request(task['url'],headers={'User-Agent':collect.USER_AGENT})
            with urllib.request.urlopen(req,timeout=10) as r:body=r.read(2_000_001)
            if len(body)>2_000_000:raise ValueError('response_limit')
            rows=collect.parse_feed(body)
            return dict(task,status='ok',raw_leads=len(rows),elapsed_seconds=round(time.monotonic()-start,3)),rows
        except Exception as e:return dict(task,status='failed',raw_leads=0,error_type=type(e).__name__,http_status=getattr(e,'code',None),elapsed_seconds=round(time.monotonic()-start,3)),[]
    with futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for route,items in pool.map(search,tasks):
            routes.append(route)
            city=next(c for c in cities if c['city_name']==route['city_name'])
            for item in items:
                candidate=collect.build_candidate(city,item,now,as_of)
                reasons=collect.future_exclusion_reasons(candidate)
                leads.append({'event_id':candidate['event_id'],'title':redact(item['title'])[0][:200],'url':item['url'],'city':city['city_name'],'topic':route['topic'],'exclusion_reasons':reasons,'start_at':candidate.get('start_at')})
                # RSS titles are discovery leads only, never imported as facts.
                rejections.update(reasons or ['rss_body_not_read'])
    config=json.loads((ROOT/'config/national-business.json').read_text(encoding='utf-8'))
    def official(source):
        return crawl_source(reader,source,as_of,{'max_index_pages':2,'max_articles_per_source':4})
    with futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for rows,route in pool.map(official,config['sources']):raw.extend(rows);routes.append(dict(route,lane='official'))
    imports=[];evidence=[]
    state=json.loads((ROOT/'site/api/business/state.json').read_text(encoding='utf-8'))
    known={key(r):r['event_id'] for r in state['events'].values()};seen=set();duplicates=0
    for row in raw:
        reasons=[]
        if not row.get('start_at'):reasons.append('no_unique_explicit_future_event_date')
        if not row.get('city_name') and row.get('scope_level') not in {'national','province','origin_market'}:reasons.append('city_not_established')
        if re.search(r'成功举办|顺利举行|圆满|回顾|工作会议|视频会|党委|党组|课题|项目申报',row['event_name']):reasons.append('non_destination_or_past_report')
        try:draft=export(row,now) if not reasons else None
        except (ValueError,KeyError,TypeError) as e:reasons.append(str(e));draft=None
        if draft:
            identity=key(draft)
            if identity in seen:duplicates+=1;reasons.append('duplicate_identity');draft=None
            else:
                seen.add(identity)
                if identity in known:draft['event_id']=known[identity]
                imports.append(draft)
        rejections.update(reasons)
        evidence.append({'event_id':row['event_id'],'event_name':redact(row['event_name'])[0][:200],'city_name':row.get('city_name'),'scope_level':row.get('scope_level'),'event_type':row['event_type'],'source_url':row['source_url'],'start_at':row.get('start_at'),'reason':reasons,'accepted':draft is not None})
    isolated=out/'snapshot'
    if isolated.exists():raise ValueError('new_snapshot_directory_required')
    shutil.copytree(ROOT/'site/api',isolated/'api')
    # Proposals require the review step; never assemble unreviewed discoveries.
    payload=build(isolated/'api/v1',imports=[],bootstrap=True)
    matrix=[]
    for city in cities:
        for topic in TOPICS:
            rr=[r for r in routes if r.get('city_name')==city['city_name'] and r.get('topic')==topic]
            added=[r for r in imports if r.get('city_name')==city['city_name'] and r['event_type']==topic]
            retained=[r for r in payload['calendar']['data'] if r.get('city_name')==city['city_name'] and r['event_type']==topic]
            matrix.append({'city':city['city_name'],'topic':topic,'queries_attempted':len(rr),'queries_ok':sum(r['status']=='ok' for r in rr),'raw_leads':sum(r.get('raw_leads',0) for r in rr),'new_body_candidates':len(added),'retained_calendar':len(retained),'coverage':'partial' if retained else 'gap_not_no_events'})
    result={'as_of':as_of.isoformat(),'observed_at':now,'base_sha':config['base_sha'],'cities':len(cities),'topics':list(TOPICS),'raw_rss_leads':len(leads),'body_records':len(raw),'valid_imports':len(imports),'new_identities':len(set(r['event_id'] for r in imports)-set(state['events'])),'duplicates':duplicates,'exclusions':dict(rejections),'search_calls':len(tasks),'paid_calls':0,'workers':workers,'elapsed_seconds':round(time.monotonic()-started,3),'autonomous_input':'city_topic_and_index_roots_only','holdout_in_input':False,'discovery_rate':'NOT_ACCEPTED_NO_INDEPENDENT_DENOMINATOR','routes':routes,'body_checks':[{k:v for k,v in c.items() if k not in {'raw_file'}} for c in reader.checks],'production_snapshot_modified':False,'matrix':matrix}
    for name,value in [('run',result),('leads',leads),('body-candidates',evidence),('agent-import',{'schema_version':'agent-import-1','data':imports})]:
        (out/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in {'routes','body_checks','matrix'}},ensure_ascii=True))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True);a=p.parse_args();run(a.output,a.as_of)
