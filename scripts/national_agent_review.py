"""Opt-in bounded free search supplement, never an unattended production service."""
import argparse,json,time,concurrent.futures as futures,re
from pathlib import Path
from datetime import date,datetime,timezone
from .national_business import ROOT,key,export
from . import collect
from .search_provider import search
from .phase3_discovery import Reader,extract_article,RELEVANT
from .phase3_public_evidence import redact
from .business_service import build

def review_reasons(row):
    if not row.get('start_at'):return ['requires_manual_date_or_signal_review']
    if re.search(r'^官宣|^审批通过|有几场|时间表|日历查询',row['event_name']):return ['named_event_requires_manual_split']
    return []

def run(output,as_of):
    out=output.resolve()
    if not out.is_relative_to(ROOT/'review'):raise ValueError('isolated_output_required')
    out.mkdir(parents=True,exist_ok=True);reader=Reader(out/'private-agent',1)
    now=datetime.now(timezone.utc).isoformat();started=time.monotonic();queries=[];bodies=[];imports=[];duplicates=0
    previous=json.loads((ROOT/'site/api/business/state.json').read_text(encoding='utf-8'))
    known={key(r):r['event_id'] for r in previous['events'].values()};seen=set()
    # Sequential search caps calls and stops on rate limiting. At most 29 calls.
    for city in collect.configured_cities():
        q=city['aliases'][0]+' 2026年12月 2027年 演唱会 体育场 考试 校历 假期 学术会议 博览会 官宣'
        result=search(q);queries.append(result)
        if result.get('http_status')==429:break
        for hit in result.get('results',[])[:3]:
            if not RELEVANT.search(hit['title']):continue
            url=hit.get('url','')
            body,check=reader.fetch(url,'agent_discovered_body')
            entry={'url':url,'query_city':city['city_name'],'access':check.get('status'),'accepted':False,'reasons':[]}
            if not body:entry['reasons'].append('body_unavailable');bodies.append(entry);continue
            row=extract_article(body,{'id':'keyless-public-search','scope':'city'},url,check['checked_at'],as_of,hit['title'])
            entry.update(event_name=redact(row['event_name'])[0][:200],city_name=row.get('city_name'),start_at=row.get('start_at'))
            if not row.get('city_name'):entry['reasons'].append('city_not_established')
            if re.search(r'汇总|一览|排期|安排时间表|成功举办|落幕|工作会议|党委|招聘信息|招聘岗位|门票预订|门票预约',row['event_name']):entry['reasons'].append('roundup_or_non_event')
            if not RELEVANT.search(row['event_name']):entry['reasons'].append('not_event_title')
            if entry['reasons']:bodies.append(entry);continue
            reasons=review_reasons(row)
            if reasons:entry['reasons'].extend(reasons);bodies.append(entry);continue
            try:draft=export(row,check['checked_at'])
            except (ValueError,KeyError,TypeError) as e:entry['reasons'].append(str(e));bodies.append(entry);continue
            k=key(draft)
            if k in seen:duplicates+=1;entry['reasons'].append('duplicate');bodies.append(entry);continue
            seen.add(k)
            if k in known:draft['event_id']=known[k]
            draft['discovery_lane']='bounded_free_agent'
            imports.append(draft);entry['accepted']=True;entry['event_id']=draft['event_id'];bodies.append(entry)
    report={'as_of':as_of.isoformat(),'observed_at':now,'search_calls':len(queries),'search_budget':len(collect.configured_cities()),'paid_calls':0,'autonomous_input':'city_topics_only_no_artist_names_or_body_urls','unattended_production_service':False,'queries':queries,'body_results':bodies,'duplicates':duplicates,'valid_imports':len(imports),'new_identities':len(set(r['event_id'] for r in imports)-set(previous['events'])),'discovery_rate':'NOT_ACCEPTED_NO_INDEPENDENT_DENOMINATOR','elapsed_seconds':round(time.monotonic()-started,3),'body_checks':[{k:v for k,v in c.items() if k!='raw_file'} for c in reader.checks]}
    for name,v in [('agent-run',report),('agent-supplement',{'schema_version':'agent-import-1','data':imports})]:(out/(name+'.json')).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in {'queries','body_results','body_checks'}},ensure_ascii=True))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True);a=p.parse_args();run(a.output,a.as_of)
