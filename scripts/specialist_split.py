"""Split explicit card dates/cities only; no tour-stop or year invention."""
import re,hashlib
from datetime import date

def date_range(text):
    m=re.search(r'(20\d{2})[-./](\d{1,2})[-./](\d{1,2})(?:\s*[~～至-]\s*(?:(20\d{2})[-./])?(\d{1,2})[-./](\d{1,2}))?',text)
    if not m:return None
    try:
        a=date(int(m[1]),int(m[2]),int(m[3]));b=date(int(m[4] or m[1]),int(m[5]),int(m[6])) if m[5] else a
    except ValueError:return None
    if b<a:return None
    return a.isoformat(),b.isoformat(),m[0]

def split_expo(text,cities,source_url,observed_at):
    lines=[re.sub(r'^[\ue000-\uf8ff]+','',s.strip()) for s in text.splitlines() if s.strip()]
    rows=[]
    for i,line in enumerate(lines):
        dates=date_range(line)
        if not dates or i<1 or i+1>=len(lines):continue
        title=lines[i-1];city_label=lines[i+1]
        found=[c for c in cities if city_label in [c['city_name']]+c['aliases']]
        if len(found)!=1 or not re.search('展|博览会|大会',title):continue
        city=found[0]['city_name']
        rows.append({'event_id':'spec_'+hashlib.sha256((source_url+'|'+title+'|'+city+'|'+dates[0]).encode()).hexdigest()[:16],'event_name':title[:200],'event_type':'exhibition','city_name':city,'scope_level':'city','start_at':dates[0],'end_at':dates[1],'source_url':source_url,'short_evidence':[line[:160],city_label[:160]],'observed_at':observed_at,'observation_type':'observed','discovery_lane':'automatic'})
    return rows
