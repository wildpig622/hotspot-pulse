"""Reproducibly assemble national pending trial data under review/, never deploy."""
import argparse,json,shutil,hashlib
from datetime import datetime,timezone
from pathlib import Path
from .business_service import build
from .national_updates import refresh
ROOT=Path(__file__).resolve().parents[1]

def assemble(output,network=False,now=None):
    output=Path(output).resolve();now=now or datetime.now(timezone.utc)
    if not output.is_relative_to(ROOT/'review') or output==ROOT/'review':raise ValueError('new_review_subdirectory_required')
    if output.exists():raise ValueError('new_output_required')
    shutil.copytree(ROOT/'site',output/'site');api=output/'site/api/v1'
    for name in ['national-business-20261201','specialist-coverage-20261201']:
        batch=json.loads((ROOT/'docs'/name/'agent-import.json').read_text(encoding='utf-8'))
        build(api,now,imports=batch['data'],bootstrap=True)
    state=json.loads((output/'site/api/business/state.json').read_text(encoding='utf-8'))
    baseline=json.loads((ROOT/'docs/national-trial-20261201/baseline-manifest.json').read_text(encoding='utf-8'))
    if not set(baseline['event_ids'])<=set(state['events']):raise ValueError('historical_identity_missing')
    if not set(baseline['observation_ids'])<={o['observation_id'] for o in state['observations']}:raise ValueError('historical_observation_missing')
    for key,review in baseline['review_statuses'].items():
        if state['events'][key]['review_status']!=review:raise ValueError('historical_review_changed')
    # These are minimal, collector-generated observations from two real runs,
    # not invented manual rows or an extra claim of a network collection.
    for filename in ['round-1-import.json','round-2-import.json','agent-import.json']:
        batch=json.loads((ROOT/'docs/national-trial-20261201'/filename).read_text(encoding='utf-8'))
        build(api,now,imports=batch['data'],bootstrap=True)
    cached=json.loads((ROOT/'docs/national-trial-20261201/round-2-report.json').read_text(encoding='utf-8'))
    cached['replayed_in_candidate_assembly']=True
    batch=json.loads((ROOT/'docs/national-trial-20261201/round-2-import.json').read_text(encoding='utf-8'))
    # Preserve actual collection times and health without claiming another run.
    refresh(api,now,config={'enabled':True},collector=lambda **kwargs:(batch['data'],cached))
    config=json.loads((ROOT/'config/national-updates.json').read_text(encoding='utf-8'));config['enabled']=True
    result=refresh(api,now,config=config) if network else {'attempted':False,'reason':'explicit_network_flag_required'}
    report={'prepared':True,'deployed':False,'network':result,'history_preserved':True,'source_config_enabled_only_in_isolation':True,'production_flag_enabled':False,'api_hashes':{p.relative_to(output/'site').as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in (output/'site/api').rglob('*.json')}}
    (output/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--collect',action='store_true');a=p.parse_args();r=assemble(a.output,a.collect);print(json.dumps({'prepared':r['prepared'],'history_preserved':r['history_preserved'],'deployed':False}))
