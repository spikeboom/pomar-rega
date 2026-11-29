import unittest
from datetime import date, timedelta
from unittest.mock import patch

from limited_planner import PlantPlanner, build_limited
from paired_planner import evaluate_pair, group_repeated_stops, preserves_doses, remaining_grouped_plan
from planner import targets_for
from test_planner import sample


class PairedStopTests(unittest.TestCase):
    def setUp(self):
        mapped = sample()
        mapped['irrigation'] = {'distribution': 'uniform', 'radius': 1., 'flow': 8.}
        mapped['items'].append(mapped['items'][0] | {'id':'neighbor', 'treeNo':77, 'x':3.})
        targets = targets_for(mapped, [], {p['id']:{'volume_l':200, 'area_m2':8, 'interval_days':4}
                                           for p in mapped['items']})
        self.model = PlantPlanner(mapped, targets)
        self.soil = PlantPlanner(mapped, targets, resolution=.1, candidates=False)
        self.point = {'id':'shared', 'x':2.75, 'y':2.75, 'minutes':4.}
        self.day = date(2026, 11, 22)
        self.next_day = self.day + timedelta(days=1)

    def group(self, today, tomorrow, protected_stops=()):
        plan = {'points':today, 'max_stops':2}
        return group_repeated_stops(self.model, self.soil, [], plan, {'points':tomorrow, 'max_stops':1},
                                    str(self.day), str(self.next_day), protected_stops)

    def test_can_bring_forward_shared_stop_without_losing_credit_for_either_tree(self):
        point = self.point
        first, second = self.group([point], [point])
        self.assertEqual(first['points'], [point | {'minutes':8.}])
        self.assertEqual(second['points'], [])
        self.assertEqual(second['max_stops'], 1)
        self.assertTrue(all(r['credited_l'] > 0 for r in first['reports']))
        self.assertEqual(first['grouped_stops'][0]['to'], str(self.day))
        self.assertTrue(all(not c['over_limit'] for c in first['coverage_cells']))

    def test_soil_can_force_merge_into_tomorrow_and_real_confirmations_count_once(self):
        for soil in (self.model, self.soil):
            soil.stored = [max(0.,capacity-11.) if owners else 0.
                           for capacity,owners in zip(soil.capacity,soil.owners)]
            soil.refresh_headroom()
        first, second = self.group([self.point], [self.point])
        self.assertEqual(first['points'], [])
        expected = self.point | {'minutes':8.}
        self.assertEqual(second['points'], [expected])
        protected_first, protected_second = self.group([self.point], [self.point], {self.point['id']})
        self.assertEqual(protected_first['points'], [self.point])
        self.assertIsNone(protected_second)
        self.soil.advance()
        self.soil.water([expected], self.model.config, self.model.flow)
        record = {'point':expected, 'config':self.model.config, 'flow':self.model.flow}
        remaining = remaining_grouped_plan(self.model, self.soil, second, [record])
        self.assertEqual(remaining['points'], [])
        self.assertEqual(remaining['completed_stops'], 1)
        self.assertIsNone(remaining_grouped_plan(self.model, self.soil, second,
                                                [record | {'point':expected | {'minutes':2}}]))

    def test_dose_completed_today_cannot_be_delayed_until_tomorrow(self):
        self.soil.balance['neighbor'] = 10.
        original = evaluate_pair(self.soil, ([self.point], [self.point]), check_practical=False)
        delayed = evaluate_pair(self.soil, ([], [self.point | {'minutes':8}]), check_practical=False)
        self.assertIn('neighbor', original[0].completed)
        self.assertFalse(preserves_doses(original, delayed))

    def test_projection_uses_the_paired_day_and_respects_a_day_without_watering(self):
        def project(requested, today, skips=(), events=()):
            return build_limited(self.model.map, [], {}, events, [], .8, requested, today, set(skips),
                                 max_stops=2,
                                 variable_stops_from=self.day, group_stops_from=self.day,
                                 day_limits={str(self.next_day):1})

        # A busca diária encontra a mesma posição nos dois dias. Verifica o
        # fluxo completo de projeção e a chegada do segundo dia sem confirmação.
        with patch.object(PlantPlanner, 'choose', return_value=([self.point], True)):
            first = project(self.day, self.day)
            second = project(self.next_day, self.day)
            arrived = project(self.next_day, self.next_day)
            self.assertEqual(first['points'][0]['minutes'], 8)
            self.assertEqual(second['points'], [])
            self.assertEqual(second['max_stops'], 1)
            self.assertTrue(arrived['points'])
            self.assertNotEqual(second['reports'], arrived['reports'])
            skipped = project(self.day, self.day, skips=[str(self.next_day)])
            self.assertEqual(skipped['points'], [self.point])
            rain = [{'date':str(self.next_day), 'kind':'rain', 'basis':'rain_cycle_reference'}]
            rainy = project(self.next_day, self.day, events=rain)
            self.assertEqual(rainy['points'], [])
            self.assertNotIn('grouped_stops', rainy)

    def test_no_common_position_keeps_original_plan(self):
        first, second = self.group([self.point], [])
        self.assertEqual(first['points'], [self.point])
        self.assertIsNone(second)
