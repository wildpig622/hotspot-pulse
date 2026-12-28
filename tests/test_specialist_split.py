import unittest
from scripts.specialist_split import split_expo,date_range

class SplitTests(unittest.TestCase):
    def test_same_card_city_and_explicit_year_only(self):
        cities=[{'city_name':'成都市','aliases':['成都']},{'city_name':'武汉市','aliases':['武汉']}]
        text='成都\n2027西部产业展\n2027-04-27 ~ 04-29\n成都\n2027武汉会展\n2027-03-28 ~ 03-31\n武汉'
        rows=split_expo(text,cities,'https://example.org/plan','2026-12-01T03:00:00Z')
        self.assertEqual([(r['city_name'],r['start_at'],r['end_at']) for r in rows],[('成都市','2027-04-27','2027-04-29'),('武汉市','2027-03-28','2027-03-31')])
        self.assertEqual(rows,split_expo(text,cities,'https://example.org/plan','2026-12-01T03:00:00Z'))
        self.assertNotIn('sessions',rows[0]) # date span never manufactured into daily sessions
        self.assertEqual(split_expo('2027成都展\n4月27日\n成都',cities,'https://example.org','2026-12-01T03:00:00Z'),[])
    def test_dates_and_missing_year_are_not_repaired(self):
        self.assertIsNone(date_range('12月31日'))
        self.assertIsNone(date_range('2027-02-30'))
        self.assertIsNone(date_range('2027-12-31 ~ 01-02'))
        self.assertEqual(date_range('2026-12-31 ~ 2027-01-02')[:2],('2026-12-31','2027-01-02'))
