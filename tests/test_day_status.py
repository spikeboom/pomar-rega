import json
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
import planner_api
from engine import calculate
from planner import build_plan
from test_planner import sample


class DayStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = server.DB
        server.DB = Path(self.temp.name) / 'test.sqlite3'
        server.initialize()
        self.today = date.today()
        self.day = self.today.isoformat()
        self.map = sample()
        self.map['irrigation']['distribution'] = 'uniform'
        with server.connect() as db:
            db.execute("UPDATE project_documents SET content=? WHERE key='map'", (json.dumps(self.map),))

    def tearDown(self):
        server.DB = self.old_db
        self.temp.cleanup()

    def post(self, route, payload):
        with server.connect() as db:
            return planner_api.post('/api/route/' + route, payload, db, server.number)

    def mark(self, flag, enabled=True, day=None):
        return self.post('day-status', {'date':day or self.day, 'flag':flag, 'enabled':enabled})

    def build(self, day=None):
        return self.post('build', {'date':day or self.day})

    def test_full_rain_is_idempotent_no_mm_undo_restores_plan(self):
        original = self.build()
        self.mark('rain_full'); self.mark('rain_full')
        wet = self.build()
        self.assertEqual(wet['minutes'], 0)
        self.assertTrue(wet['day_status']['rain_full'])
        with server.connect() as db:
            rain = list(db.execute('SELECT * FROM events'))
            self.assertEqual(len(rain), 1)
            self.assertIsNone(rain[0]['amount'])
            self.assertEqual(rain[0]['basis'], 'rain_cycle_reference')
        self.mark('rain_full', False); self.mark('rain_full', False)
        self.assertEqual(self.build()['points'], original['points'])

    def test_no_water_keeps_deficit_and_combines_with_rain(self):
        self.mark('no_water'); self.mark('no_water')
        skipped = self.build()
        self.assertTrue(skipped['day_status']['no_water'])
        self.assertGreater(skipped['minutes'], 0)
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM unwatered_days').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 0)
        self.mark('rain_full')
        wet = self.build()
        self.assertTrue(wet['day_status']['no_water'])
        self.assertTrue(wet['day_status']['rain_full'])
        self.assertEqual(wet['minutes'], 0)
        self.mark('rain_full', False)
        self.assertGreater(self.build()['minutes'], 0)
        self.mark('no_water', False)
        self.assertFalse(self.build()['day_status']['no_water'])

    def test_past_consultation_and_marks_ignore_later_rain(self):
        past = (self.today-timedelta(days=2)).isoformat()
        original = self.build(past)
        self.assertTrue(original['historical'])
        self.assertFalse(original['forecast'])
        self.mark('rain_full')
        self.assertEqual(self.build(past)['points'], original['points'])
        self.mark('rain_full', day=past)
        self.assertEqual(self.build(past)['minutes'], 0)
        self.mark('rain_full', False, day=past)
        self.assertEqual(self.build(past)['points'], original['points'])
        with self.assertRaisesRegex(ValueError, 'passado'):
            self.post('confirm', {'run_id':original['id'], 'point_id':original['points'][0]['id'], 'minutes':1})
        self.assertTrue(self.build('2000-01-01')['historical'])

    def test_reject_future_flags_and_preserve_measured_rain(self):
        for flag in ['rain_full', 'no_water']:
            with self.assertRaises(ValueError):
                self.mark(flag, day=(self.today+timedelta(days=1)).isoformat())
        with server.connect() as db:
            db.execute("INSERT INTO events(date,kind,amount) VALUES(?,'rain',12)", (self.day,))
        with self.assertRaisesRegex(ValueError, 'medida'):
            self.mark('rain_full')
        self.mark('rain_full', False)
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT amount FROM events').fetchone()[0], 12)

    def test_reject_conflicting_actual_watering_and_stale_plans(self):
        old = self.build()
        payload = {'run_id':old['id'], 'point_id':old['points'][0]['id'], 'minutes':1}
        self.mark('no_water')
        with self.assertRaisesRegex(ValueError, 'Não reguei'):
            self.post('confirm', payload)
        self.mark('no_water', False)
        self.mark('rain_full')
        with self.assertRaisesRegex(ValueError, 'mudaram'):
            self.post('confirm', payload)
        self.mark('rain_full', False)
        new = self.build()
        self.post('confirm', {**payload, 'run_id':new['id'], 'point_id':new['points'][0]['id']})
        with self.assertRaisesRegex(ValueError, 'Há rega'):
            self.mark('no_water')
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0], 1)
            db.execute('DELETE FROM sprinkler_done')
            db.execute("INSERT INTO events(date,kind,plant_id,amount) VALUES(?,'water',1,10)", (self.day,))
        with self.assertRaisesRegex(ValueError, 'Há rega'):
            self.mark('no_water')

    def test_backup_restores_flags_and_references(self):
        self.mark('rain_full'); self.mark('no_water')
        with server.connect() as db:
            dump = '\n'.join(db.iterdump())
        with sqlite3.connect(':memory:') as restored:
            restored.row_factory = sqlite3.Row
            restored.executescript(dump)
            status = planner_api.day_status(restored, self.day)
            self.assertTrue(status['rain_full'])
            self.assertTrue(status['no_water'])
            self.assertIsNone(status['rain_mm'])

    def test_v4_migration_preserves_existing_events(self):
        legacy_schema=(server.ROOT/'schema.sql').read_text().replace(
            "('quantity', 'cycle_reference', 'rain_observation', 'rain_cycle_reference')",
            "('quantity', 'cycle_reference', 'rain_observation')").replace(
            "basis IN ('rain_observation', 'rain_cycle_reference')", "basis = 'rain_observation'")
        with sqlite3.connect(':memory:') as db:
            db.executescript(legacy_schema)
            db.execute("INSERT INTO events(date,kind,basis,notes) VALUES('2026-11-07','rain','rain_observation','original')")
            before = list(db.execute('SELECT * FROM events'))
            db.commit()
            db.executescript((server.ROOT/'migrate_v4.sql').read_text())
            self.assertEqual(list(db.execute('SELECT * FROM events')), before)
            db.execute("INSERT INTO events(date,kind,basis) VALUES('2026-11-08','rain','rain_cycle_reference')")
            self.assertIsNone(db.execute("SELECT amount FROM events WHERE date='2026-11-08'").fetchone()[0])


class DayStatusModelTests(unittest.TestCase):
    def test_calendar_rain_resets_all_cycles_without_reported_liters(self):
        today=date(2026,11,9)
        plants=[{'id':i,'name':str(i),'volume_l':100*i,'interval_days':i+1,'area_m2':10} for i in range(1,5)]
        events=[{'date':str(today),'kind':'rain','basis':'rain_cycle_reference','amount':None}]
        result=calculate(plants,events,{'rain_efficiency':.8},today,8,today)
        self.assertTrue(result['days'][0]['rain_full'])
        for item in result['days'][0]['items']:
            self.assertEqual(item['liters'],0)
            self.assertEqual(item['watered_l'],0)
            self.assertEqual(item['rain_credit_l'],0)
        for p in plants:
            self.assertEqual(result['next_due'][p['id']], str(today+timedelta(days=p['interval_days'])))

    def test_skipped_today_is_not_assumed_watered_in_both_models(self):
        today=date(2026,11,9);tomorrow=today+timedelta(days=1)
        plants=[{'id':1,'name':'Teste','volume_l':100,'interval_days':4,'area_m2':10}]
        result=calculate(plants,[],{'rain_efficiency':.8},today,3,today,skipped_dates=[str(today)])
        self.assertEqual(result['next_due'][1], str(tomorrow))
        self.assertTrue(result['days'][0]['no_water'])
        self.assertEqual(result['days'][0]['items'][0]['scheduled_minutes'], 0)
        self.assertEqual(result['days'][1]['items'][0]['liters'], 100)
        m=sample();m['irrigation']['distribution']='uniform'
        baseline=build_plan(m,[],{},[],[],.8,tomorrow,today)
        skipped=build_plan(m,[],{},[],[],.8,tomorrow,today,skipped_dates=[str(today)])
        self.assertGreater(skipped['minutes'],baseline['minutes'])
        full_rain=[{'date':str(today),'kind':'rain','basis':'rain_cycle_reference','amount':None}]
        wet=build_plan(m,[],{},full_rain,[],.8,tomorrow,today,skipped_dates=[str(today)])
        self.assertEqual(wet['minutes'],0)
