import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from scripts.prepare_national_trial import assemble, ROOT
from scripts.prepare_rollback import api_hashes
from scripts.refresh_service import run
from scripts import collect

NOW = datetime(2026, 12, 1, 4, tzinfo=timezone.utc)


class NationalTrialTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'review').mkdir(exist_ok=True)

    def test_replay_preserves_original_history_decisions_and_consumer_bytes(self):
        baseline = json.loads((ROOT/'docs/national-trial-20261201/baseline-manifest.json').read_text(encoding='utf-8'))
        before = api_hashes(ROOT/'site')
        with tempfile.TemporaryDirectory(dir=ROOT/'review') as tmp:
            output = Path(tmp)/'trial'
            assemble(output, now=NOW)
            state = json.loads((output/'site/api/business/state.json').read_text(encoding='utf-8'))
            self.assertTrue(set(baseline['event_ids']) <= set(state['events']))
            self.assertTrue(set(baseline['observation_ids']) <= {o['observation_id'] for o in state['observations']})
            for key, status in baseline['review_statuses'].items():
                self.assertEqual(state['events'][key]['review_status'], status)
            after = api_hashes(output/'site')
            status=json.loads((output/'site/api/business/national-status.json').read_text(encoding='utf-8'))
            self.assertTrue(status['replayed_in_candidate_assembly'])
            for key, value in before.items():
                if key.startswith(('v1/','v2/')):
                    self.assertEqual(value, after[key])
            # Shared national exam reuses its prior identity, never a city clone.
            self.assertNotIn('national_exam_2027', state['events'])
            self.assertEqual(sum(e.get('scope_level')=='national' and '2027年全国硕士' in e['event_name'] for e in state['events'].values()), 1)
        self.assertEqual(api_hashes(ROOT/'site'), before)

    def test_staged_national_failure_keeps_business_and_rejected_base_never_calls_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            api=Path(tmp)/'api/v1';shutil.copytree(ROOT/'site/api',api.parent)
            captured=[]
            def failed_national(**kwargs):
                staged=collect.SITE_API
                self.assertNotEqual(staged, api)
                captured.append((staged.parent/'business/state.json').read_bytes())
                raise TimeoutError('controlled_failure')
            result=run(api,collector=lambda **k:0,checker=lambda *a,**k:{'errors':[]},now=NOW,
                       national_config={'enabled':True},national_collector=failed_national)
            self.assertTrue(result['collection_ok'])
            self.assertEqual((api.parent/'business/state.json').read_bytes(),captured[0])
            status=json.loads((api.parent/'business/national-status.json').read_text(encoding='utf-8'))
            self.assertFalse(status['all_sources_ok'])
            result=run(api,collector=lambda **k:0,checker=lambda *a,**k:{'errors':['rejected_base']},now=NOW,
                       national_config={'enabled':True},national_collector=lambda **k:self.fail('must not collect after failed base'))
            self.assertFalse(result['collection_ok'])
