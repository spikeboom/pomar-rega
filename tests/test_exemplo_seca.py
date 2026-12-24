import unittest

from exemplo_seca import example


class DrySpellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = example()

    def test_scenarios(self):
        plans = self.data['plans']
        self.assertEqual(len(plans), 9)
        self.assertEqual({(p['day'], p['radius']) for p in plans},
                         {(d, r) for d in (4, 5, 6) for r in (1, 1.43, 2)})
        for plan in plans:
            self.assertLessEqual(len(plan['stops']), self.data['limit'])
            for stop in plan['stops']:
                self.assertTrue(0 < stop['x'] < self.data['width'])
                self.assertTrue(0 < stop['y'] < self.data['height'])
                self.assertGreaterEqual(stop['minutes'], 2)
            self.assertEqual(len(plan['balances']), len(self.data['trees']))
            for balance, tree in zip(plan['balances'], self.data['trees']):
                self.assertTrue(0 <= balance['credit'] <= balance['need'] <= tree['dose'])

    def test_dry_spell_and_follow_up(self):
        today, tomorrow, after = [p for p in self.data['plans'] if p['radius'] == 1.43]
        self.assertTrue(all(b['due'] for b in today['balances']))
        self.assertEqual(sum(s['minutes'] for s in today['stops']), 80)
        self.assertEqual([sum(b['due'] for b in p['balances']) for p in (tomorrow, after)], [3, 3])
        self.assertFalse(next(p for p in self.data['plans'] if p['radius'] == 2 and p['day'] == 6)['stops'])
