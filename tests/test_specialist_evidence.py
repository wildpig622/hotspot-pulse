import json,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8'))

class EvidenceContractTests(unittest.TestCase):
    def test_previous_review_identities_and_states_survive(self):
        previous=read('docs/national-business-20261201/event-catalog.json')
        current={r['event_id']:r for r in read('docs/specialist-coverage-20261201/event-catalog.json')}
        for old in previous:
            self.assertIn(old['event_id'],current)
            self.assertEqual(current[old['event_id']]['review_status'],old['review_status'])
            self.assertEqual(current[old['event_id']].get('start_at'),old.get('start_at'))

    def test_lane_accounting_and_scope_do_not_turn_national_into_city(self):
        rows=read('docs/specialist-coverage-20261201/agent-import.json')['data']
        self.assertEqual({r['discovery_lane'] for r in rows},{'automatic','human_assisted','targeted_supplement'})
        for r in rows:
            if r['scope_level'] in {'national','province'}:self.assertFalse(r.get('city_name'))
            if '日期冲突' in r['event_name']:
                self.assertTrue(r['date_review_required']);self.assertFalse(r.get('start_at'))
            self.assertNotIn('review_status',r)

    def test_directory_has_every_city_and_role_without_homepage_promotion(self):
        cities=read('config/cities.json');rows=read('docs/specialist-coverage-20261201/source-directory.json')['data']
        roles={'stadium','convention','exam_education','tourism','university'}
        self.assertEqual({(r['city'],r['role']) for r in rows},{(c['city_name'],role) for c in cities for role in roles})
        for r in rows:
            if r['status']=='specific_column_content_read':
                self.assertTrue(any(c['status']=='column_content_read' for c in r['columns']))

    def test_independent_festival_cells_and_complete_city_comparison(self):
        cities=read('config/cities.json');rows=read('docs/specialist-coverage-20261201/coverage-matrix.json')
        self.assertEqual({r['city'] for r in rows if r['event_type']=='festival'},{c['city_name'] for c in cities})
