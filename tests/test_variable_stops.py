import json
import math
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import planner_api
import server
from limited_planner import PlantPlanner
from planner import targets_for
from test_limited_planner import orchard


class VariableStopTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = patch.object(server, 'DB', Path(directory.name) / 'test.sqlite3')
        database.start()
        self.addCleanup(database.stop)
        server.initialize()
        self.today = date.today().isoformat()
        self.tomorrow = (date.today() + timedelta(days=1)).isoformat()
        with server.connect() as db:
            mapped = orchard() | {"version": 1}
            mapped["irrigation"]["showHeat"] = True
            db.execute("UPDATE project_documents SET content=? WHERE key='map'", (json.dumps(mapped),))
        self.post('preferences', max_stops=6)

    def post(self, route, **payload):
        with server.connect() as db:
            return planner_api.post('/api/route/' + route, payload, db, server.number)

    def build(self, day):
        return self.post('build', date=day, mode='nine')

    def test_override_changes_projection_and_reset_restores_it(self):
        normal = self.build(self.tomorrow)
        today = self.build(self.today)
        self.post('day-limit', date=self.today, max_stops=1)
        server.initialize()
        reduced = self.build(self.today)
        self.assertEqual(len(reduced['points']), 1)
        self.assertEqual(reduced['day_limit'], 1)
        self.assertEqual(reduced['preferences']['max_stops'], 6)
        with self.assertRaisesRegex(ValueError, 'Recalcule'):
            self.post('confirm', run_id=today['id'], point_id=today['points'][0]['id'], minutes=1)
        tomorrow = self.build(self.tomorrow)
        self.assertIsNone(tomorrow['day_limit'])
        self.assertEqual(tomorrow['max_stops'], 6)
        self.assertNotEqual(normal['reports'], tomorrow['reports'])
        self.post('day-limit', date=self.today, max_stops=None)
        restored = self.build(self.tomorrow)
        self.assertEqual(normal['reports'], restored['reports'])
        self.assertEqual(normal['points'], restored['points'])

    def test_override_above_default_and_confirmed_points(self):
        self.post('preferences', max_stops=1)
        self.post('day-limit', date=self.today, max_stops=3)
        original = self.build(self.today)
        for _ in range(2):
            point = original['points'][0]
            self.post('confirm', run_id=original['id'], point_id=point['id'], minutes=point['minutes'])
            original = self.build(self.today)
            for p in original['points']:
                self.assertGreaterEqual(math.hypot(p['x']-point['x'], p['y']-point['y']), .7)
        self.assertEqual(original['remaining_stops'], 1)
        self.post('day-limit', date=self.today, max_stops=None)
        exhausted = self.build(self.today)
        self.assertEqual(exhausted['completed_stops'], 2)
        self.assertEqual(exhausted['points'], [])
        for bad in (0, 51, 1.5, True):
            with self.assertRaises(ValueError):
                self.post('day-limit', date=self.today, max_stops=bad)

    def test_skipped_yesterday_offers_more_stops_until_a_day_limit_is_saved(self):
        self.assertIsNone(self.build(self.today)['recovery_stop_limit'])
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.post('day-status', date=yesterday, flag='no_water', enabled=True)
        plan = self.build(self.today)
        self.assertEqual(plan['recovery_stop_limit'], 8)
        self.assertEqual(plan['max_stops'], 6)
        self.assertIsNone(self.build(self.tomorrow)['recovery_stop_limit'])

        self.post('day-limit', date=self.today, max_stops=plan['recovery_stop_limit'])
        expanded = self.build(self.today)
        self.assertEqual(expanded['max_stops'], 8)
        self.assertIsNone(expanded['recovery_stop_limit'])
        self.assertEqual(self.build(self.tomorrow)['max_stops'], 6)

        self.post('day-limit', date=self.today, max_stops=None)
        self.post('day-status', date=self.today, flag='rain_full', enabled=True)
        self.assertIsNone(self.build(self.today)['recovery_stop_limit'])

    def test_build_protects_yesterdays_deferred_stop_and_ignores_historical_queries(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        plan = {
            'mode': 'nine', 'forecast': False, 'historical': False,
            'map': orchard(), 'day_status': {'no_water': False},
            'grouped_stops': [{'id': 'P0001', 'from': yesterday, 'to': self.today}],
        }
        with server.connect() as db:
            db.executemany('INSERT INTO sprinkler_runs(id,date,content) VALUES(?,?,?)', [
                ('original', yesterday, json.dumps(plan)),
                ('skipped', yesterday, json.dumps(plan | {'day_status': {'no_water': True}, 'grouped_stops': []})),
                ('historical', yesterday, json.dumps(plan | {'historical': True, 'grouped_stops': []})),
            ])
        with patch.object(planner_api, 'build_plan', wraps=planner_api.build_plan) as build:
            self.build(self.today)
            self.assertEqual(build.call_args.kwargs['protected_stops'], {'P0001'})

    def test_partial_watering_yesterday_offers_more_stops(self):
        yesterday = date.today() - timedelta(days=1)

        class Yesterday(date):
            @classmethod
            def today(cls):
                return yesterday

        with server.connect() as db:
            policy = dict.fromkeys(planner_api.route_policy(db), yesterday.isoformat())
            db.execute("UPDATE project_documents SET content=? WHERE key='route_policy'", (json.dumps(policy),))
        with patch.object(planner_api, 'date', Yesterday):
            plan = self.build(yesterday.isoformat())
            self.assertGreater(len(plan['points']), 1)
            point = plan['points'][0]
            self.post('confirm', run_id=plan['id'], point_id=point['id'], minutes=point['minutes'])

        self.assertEqual(self.build(self.today)['recovery_stop_limit'], 8)

    def test_practical_routes_drop_short_redundant_and_unproductive_stops(self):
        m = orchard()
        model = PlantPlanner(m, targets_for(m, [], {}), resolution=.1, candidates=False)
        def stop(x, y, minutes):
            return dict(x=x, y=y, minutes=minutes)
        points = [stop(2.5,2.5,8), stop(2.9,2.5,6), stop(7.5,2.5,1), stop(10,14,10)]
        routes = list(model.practical_routes(points, sorted(model.due_ids())))
        self.assertEqual([p for _,p in routes], [[points[0]]])
