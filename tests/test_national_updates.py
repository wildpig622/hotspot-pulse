import copy,gzip,json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from scripts.national_updates import refresh,collect,Reader,parse_exam_document,parse_education_document,priority
from scripts.business_service import build,relevance

NOW=datetime(2026,12,1,3,tzinfo=timezone.utc)
def item(**kw):
    r=dict(event_id='keep_id',event_name='全国试用场馆活动',city_name='成都市',event_type='concert',scope_level='city',venue_name='示例体育馆',start_at='2026-12-10',end_at='2026-12-10',source_url='https://example.org/event',short_evidence=['2026年12月10日'],observed_at=NOW.isoformat(),observation_type='observed');r.update(kw);return r

class LifecycleTests(unittest.TestCase):
    def test_disabled_adapter_performs_no_network_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            api=Path(tmp)/'v1';api.mkdir()
            with patch('scripts.national_updates.collect',side_effect=AssertionError('network')):
                self.assertFalse(refresh(api,NOW,config={'enabled':False})['attempted'])
            self.assertFalse((api.parent/'business').exists())

    def test_duplicate_status_absence_failure_and_expiry_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            api=Path(tmp)/'v1';api.mkdir();build(api,NOW);cfg={'enabled':True}
            def poll(rows):return lambda **kw:(rows,{'all_sources_ok':True,'candidate_rows':len(rows),'attempted_at':kw['now'].isoformat()})
            first=refresh(api,NOW,config=cfg,collector=poll([item()]))
            again=refresh(api,NOW,config=cfg,collector=poll([item()]))
            state=lambda:json.loads((api.parent/'business/state.json').read_text(encoding='utf-8'))
            self.assertEqual(first['new_identities'],1);self.assertEqual(again['new_identities'],0);self.assertEqual(len(state()['observations']),1)
            changed=item(observed_at=(NOW+timedelta(minutes=1)).isoformat(),observation_type='sold_out')
            refresh(api,NOW+timedelta(minutes=1),config=cfg,collector=poll([changed]))
            self.assertEqual(state()['events']['keep_id']['observation_type'],'sold_out')
            refresh(api,NOW+timedelta(minutes=2),config=cfg,collector=poll([]));saved=(api.parent/'business/state.json').read_bytes()
            failed=refresh(api,NOW+timedelta(minutes=3),config=cfg,collector=lambda **kw:(_ for _ in ()).throw(TimeoutError()))
            self.assertFalse(failed['all_sources_ok']);self.assertEqual(saved,(api.parent/'business/state.json').read_bytes())
            expired=build(api,NOW+timedelta(days=20),collection_ok=False)
            self.assertEqual(expired['calendar']['data'],[]);self.assertIn('keep_id',expired['state']['events'])

    def test_invalid_batch_cannot_overwrite_human_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            api=Path(tmp)/'v1';api.mkdir();build(api,NOW,[item()]);f=api.parent/'business/state.json';v=json.loads(f.read_text(encoding='utf-8'));v['events']['keep_id']['review_status']='verified';f.write_text(json.dumps(v),encoding='utf-8');before=f.read_bytes()
            bad=item(review_status='verified')
            r=refresh(api,NOW,config={'enabled':True},collector=lambda **kw:([bad],{}))
            self.assertFalse(r['all_sources_ok']);self.assertEqual(f.read_bytes(),before)

    def test_exam_scope_and_calendar_sections(self):
        rows=parse_exam_document('2027年全国硕士研究生招生初试时间为2026年12月19日至20日','https://example.org','2026-12-01T03:00:00Z')
        self.assertEqual(rows[0]['scope_level'],'national');self.assertNotIn('city_name',rows[0])
        text=''
        for city in ['广州','深圳','珠海']:
            text+=city+'义务教育阶段：寒假开始时间：2027年1月23日暑假开始时间：2027年7月10日普通高中阶段：寒假开始时间：2027年1月30日暑假开始时间：2027年7月17日'
        rows=parse_education_document(text,'https://example.org','2026-12-01T03:00:00Z')
        self.assertEqual(len(rows),12);self.assertTrue(all(r['start_at']==r['end_at'] for r in rows))
        with self.assertRaises(ValueError):parse_education_document(text.replace('珠海义务教育阶段','错误标题'),'https://example.org','2026-12-01T03:00:00Z')

    def test_production_adapter_has_no_experiment_or_search_import(self):
        text=(Path(__file__).resolve().parents[1]/'scripts/national_updates.py').read_text(encoding='utf-8')
        self.assertNotIn('phase3',text);self.assertNotIn('search_provider',text)

    def test_gzip_body_is_bounded_and_not_misread_as_html(self):
        import urllib.robotparser
        cfg=dict(host_interval_seconds=0,timeout_seconds=1,max_response_bytes=1000)
        class Headers:
            def get_content_charset(self):return 'utf-8'
        class Response:
            status=200;headers=Headers()
            def __init__(self,raw):self.raw=raw
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,n):return self.raw[:n]
        def reader():
            r=Reader(cfg);rp=urllib.robotparser.RobotFileParser();rp.parse([]);r.robots['https://example.org']=rp;return r
        with patch('urllib.request.urlopen',return_value=Response(gzip.compress('公开活动'.encode()))):
            self.assertEqual(reader().fetch('https://example.org/event'),'公开活动')
        with patch('urllib.request.urlopen',return_value=Response(gzip.compress(b'x'*2000))):
            with self.assertRaisesRegex(ValueError,'decoded_response_limit'):reader().fetch('https://example.org/event')

    def test_season_pass_and_named_small_show_do_not_become_priority_events(self):
        self.assertFalse(priority(dict(event_type='sports',event_name='2026赛季套票',venue_name='体育馆')))
        self.assertFalse(priority(dict(event_type='festival',event_name='三官庙庙会——艺人专场',venue_name='某LIVEHOUSE')))
        candidate=relevance(item(venue_name='哈尔滨国际会展中心亚冬馆(BC厅)'))
        self.assertEqual(candidate['review_priority'],'priority_review')
        self.assertIsNone(candidate['audience_scale'])
        self.assertEqual(candidate['lodging_increment_grade'],'unknown')
