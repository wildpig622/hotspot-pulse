import json,unittest
from datetime import date
from html.parser import HTMLParser
from scripts.national_business import query_tasks,TOPICS,ROOT,export
from scripts.collect import configured_cities
from scripts.national_agent_review import review_reasons

class Options(HTMLParser):
    def __init__(self):super().__init__();self.inside=False;self.values=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='select':self.inside=a.get('id')=='businessCity'
        if tag=='option' and self.inside:self.values.append(a.get('value'))
    def handle_endtag(self,tag):
        if tag=='select':self.inside=False

class NationalCoverageTests(unittest.TestCase):
    def test_roundup_with_one_future_date_is_not_a_named_activity(self):
        self.assertEqual(review_reasons({'event_name':'官宣！苏州演唱会＋2','start_at':'2027-03-27'}),['named_event_requires_manual_split'])
        self.assertEqual(review_reasons({'event_name':'2026年薛之谦昆明演唱会有几场','start_at':'2026-12-19'}),['named_event_requires_manual_split'])
        self.assertEqual(review_reasons({'event_name':'南京过去演出','start_at':None}),['requires_manual_date_or_signal_review'])

    def test_all_configured_cities_and_topics_without_holdout_inputs(self):
        cities=configured_cities();tasks=list(query_tasks(cities,date(2026,12,1)))
        self.assertEqual(len(tasks),len(cities)*len(TOPICS))
        self.assertEqual({t['city_name'] for t in tasks},{c['city_name'] for c in cities})
        self.assertFalse(any('ONER' in t['query'] or 'Capper' in t['query'] for t in tasks))

    def test_selector_matches_config_including_non_pilot_cities(self):
        parser=Options();parser.feed((ROOT/'site/index.html').read_text(encoding='utf-8'))
        self.assertEqual(set(parser.values),{c['city_name'] for c in configured_cities()}|{''})
        self.assertEqual(len(parser.values),len(set(parser.values)))

    def test_scope_and_no_invented_dates_for_undated_body(self):
        row={'event_id':'off_test','event_name':'全国考试公告','event_type':'exam','scope_level':'national','city_name':'西安市','source_url':'https://example.org/notice','short_evidence':['考试日期另行公告'],'date_evidence':[{'quote':'2026年12月1日发布','parsed':{}}]}
        result=export(row,'2026-12-01T01:00:00Z')
        self.assertNotIn('city_name',result);self.assertNotIn('start_at',result)
        self.assertNotIn('review_status',result)

    def test_national_review_not_wired_into_production_actions(self):
        for path in (ROOT/'.github/workflows').glob('*.yml'):
            self.assertNotIn('national_business',path.read_text(encoding='utf-8'))
            self.assertNotIn('national_agent_review',path.read_text(encoding='utf-8'))
