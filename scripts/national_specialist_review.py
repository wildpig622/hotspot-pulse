"""Explicit isolated type-first discovery and concrete source-directory checks.

Search results are leads. No candidates are automatically imported by this job.
"""
import argparse,json,concurrent.futures as futures,re,time,threading
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlsplit,urljoin
from .search_provider import search
from .collect import configured_cities
from .phase3_discovery import Reader,document,candidate_links
from .phase3_public_evidence import redact

ROOT=Path(__file__).resolve().parents[1]
SPECIALTIES={
 'concert':['全国 巡回演唱会 2026年12月 2027年 巡演 排期 主办方','全国 演唱会 2027 官宣 城市 场次','演唱会 2026年12月 巡演 2027 大麦'],
 'exam':['2027 全国 考试 时间 2026年12月 公务员 研究生','2027年 各省 公务员 笔试 时间 招录 公告','2027年 人事 考试 年度安排 官方'],
 'holiday':['2026 2027 学年 校历 寒假 全国 教育局','2027 寒假 2026 2027 校历 教育局 发布','2027 春假 秋假 校历 通知 教育局'],
 'exhibition':['2027 全国 展会 排期 年度 会展中心','2027 展览 排期 主办方 振威','2027 会议会展 年度计划 官方'],
 'festival':['2027 元宵 灯会 庙会 春节 举办 时间 官方','2026 跨年 烟花 嘉年华 文旅 时间 官方','2027 春节 文旅 节庆 旅游节 时间']}
ROLES={'stadium':'主要体育场馆 演唱会 活动 赛事 排期 官方','convention':'会展中心 展会排期 展览计划 官方','exam_education':'教育考试院 人事考试中心 考试安排 通知公告','tourism':'文化旅游局 营业性演出 审批 节庆 活动 公示','university':'大学 学术会议 会议预告 学术活动'}
AUTH=re.compile(r'\.(?:gov|edu)\.cn$|(?:neea.edu.cn|chsi.com.cn)$')

def run(output,mode):
    out=output.resolve()
    if not out.is_relative_to(ROOT/'review'):raise ValueError('isolated_review_directory_required')
    out.mkdir(parents=True,exist_ok=True);reader=Reader(out/('private-'+mode),1)
    tasks=([{'topic':k,'query':q,'lane':'automatic_type_first'} for k,qs in SPECIALTIES.items() for q in qs] if mode=='specialties' else [{'city':c['city_name'],'role':r,'query':c['aliases'][0]+' '+q,'lane':'source_directory_only'} for c in configured_cities() for r,q in ROLES.items()])
    stop=threading.Event();started=time.monotonic();results=[]
    def one(task):
        if stop.is_set():return dict(task,status='not_attempted_budget_stop',results=[])
        result=search(task['query'])
        if result.get('http_status')==429:stop.set()
        result.update(task);return result
    # The finite queue is the budget: 15 national tasks or 145 source slots.
    with futures.ThreadPoolExecutor(max_workers=3) as pool:
        for result in pool.map(one,tasks):results.append(result)
    checks=[]
    def read_task(result):
        hits=result.get('results',[])
        if mode=='directory':
            hits=sorted(hits,key=lambda h:bool(AUTH.search(urlsplit(h['url']).hostname or '')),reverse=True)[:1]
        output=[]
        for hit in hits:
            url=hit['url'];body,check=reader.fetch(url,'directory_column' if mode=='directory' else 'type_first_source')
            record={k:result[k] for k in ['topic','city','role','lane'] if k in result}
            record.update(url=url,search_title=redact(hit['title'])[0],access_status=check['status'],http_status=check.get('http_status'),body_sha256=check.get('sha256'),checked_at=check.get('checked_at'),authority='official_domain' if AUTH.search(urlsplit(url).hostname or '') else 'publisher_requires_confirmation')
            if body:
                title,text,links=document(body);articles,pages=candidate_links(body,url)
                # A homepage read is never recorded as a verified activity column.
                is_home=urlsplit(url).path in ('','/','/index.html','/index.htm')
                relevant=[(u,t) for u,t in articles if re.search('演出|展会|展览|会议|考试|校历|寒假|节庆|灯会|赛事|活动',t)]
                record.update(page_title=redact(title)[0][:200],homepage_only=is_home,column_status='readable_specific_activity_content' if relevant and not is_home else 'homepage_or_no_activity_links',activity_links=[{'url':u,'title':redact(t)[0][:160]} for u,t in relevant[:12]],next_pages=pages[:3],text_characters=len(text))
            output.append(record)
        return output
    with futures.ThreadPoolExecutor(max_workers=4) as pool:
        for rows in pool.map(read_task,results):checks.extend(rows)
    public={'mode':mode,'observed_at':datetime.now(timezone.utc).isoformat(),'tasks':len(tasks),'search_calls':sum(r.get('status')!='not_attempted_budget_stop' for r in results),'paid_calls':0,'rate_limit_stop':stop.is_set(),'input_rule':'national_event_types_first' if mode=='specialties' else 'city_and_source_role_only_not_event_inputs','queries':results,'sources':checks,'requests':[{k:v for k,v in c.items() if k!='raw_file'} for c in reader.checks],'elapsed_seconds':round(time.monotonic()-started,3),'raw_archives_public':False,'production_mutations':False}
    (out/(mode+'.json')).write_text(json.dumps(public,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'mode':mode,'search_calls':public['search_calls'],'body_checks':len(reader.checks),'sources':len(checks),'elapsed_seconds':public['elapsed_seconds']}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--mode',choices=['specialties','directory'],required=True);a=p.parse_args();run(a.output,a.mode)
