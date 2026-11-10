from datetime import date, timedelta
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import calculate
import server
import restaurar


class CycleTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 11, 7)
        self.plants = [{'id':1,'name':'Teste','volume_l':100,'interval_days':4,'area_m2':10}]
        self.settings = {'flow_lpm':10,'rain_efficiency':0.8}

    def run_model(self, events=(), days=14, start=None):
        return calculate(self.plants, events, self.settings, start or self.today, days, self.today)

    def event(self, kind, amount, offset=0):
        return {'kind':kind,'amount':amount,'plant_id':1 if kind=='water' else None,
                'date':(self.today+timedelta(days=offset)).isoformat()}

    def test_unconfirmed_today_is_suggestion_not_event(self):
        events=[]
        result=self.run_model(events)
        self.assertTrue(result['days'][0]['items'][0]['due'])
        self.assertEqual(events, [])
        self.assertEqual(result['days'][0]['events'], [])

    def test_full_watering_resets_four_day_cycle(self):
        result=self.run_model([self.event('water',100)])
        self.assertFalse(result['days'][0]['items'][0]['due'])
        self.assertTrue(result['days'][4]['items'][0]['due'])
        self.assertFalse(result['days'][3]['items'][0]['due'])

    def test_partial_rain_shifts_by_two_days(self):
        result=self.run_model([self.event('rain',6.25)]) # 50 L
        self.assertEqual(result['next_due'][1], '2026-11-09')

    def test_rain_after_watering_postpones_future(self):
        events=[self.event('water',100),self.event('rain',6.25,2)]
        result=self.run_model(events)
        self.assertEqual(result['next_due'][1], '2026-11-13')

    def test_large_rain_capped_no_infinite_credit(self):
        result=self.run_model([self.event('rain',300)])
        self.assertEqual(result['next_due'][1], '2026-11-11')

    def test_partial_watering_only_credits_actual_liters(self):
        result=self.run_model([self.event('water',25)])
        self.assertEqual(result['next_due'][1], '2026-11-08')

    def test_old_missed_days_do_not_accumulate_water_debt(self):
        result=self.run_model([self.event('water',100,-30)])
        self.assertEqual(result['days'][0]['items'][0]['liters'],100)

    def test_rain_deletion_recomputes(self):
        with_rain=self.run_model([self.event('rain',6.25)])
        without_rain=self.run_model([])
        self.assertNotEqual(with_rain['next_due'],without_rain['next_due'])

    def test_arbitrary_future_is_continuous_not_restart(self):
        full=self.run_model(days=100)
        future=self.run_model(start=self.today+timedelta(days=70),days=5)
        self.assertEqual(full['days'][70:75],future['days'])

    def test_uncalibrated_uses_explicit_estimated_default(self):
        self.settings['flow_lpm']=None
        item=self.run_model()['days'][0]['items'][0]
        self.assertEqual(item['minutes'],10)
        self.assertEqual(item['cycle_minutes'],10)
        self.assertTrue(item['flow_estimated'])
        self.assertIsNone(self.settings['flow_lpm'])

    def test_measured_flow_changes_minutes_but_preserves_dates_and_liters(self):
        self.settings['flow_lpm']=None
        events=[self.event('water',100)]
        default=self.run_model(events)
        self.settings['flow_lpm']=20
        measured=self.run_model(events)
        self.assertEqual(default['next_due'],measured['next_due'])
        self.assertEqual(default['days'][4]['items'][0]['minutes'],10)
        self.assertEqual(measured['days'][4]['items'][0]['minutes'],5)
        self.assertEqual(measured['days'][0]['items'][0]['scheduled_minutes'],0)
        self.assertEqual(measured['days'][0]['events'],events)

    def test_fractional_interval_rounds_to_next_day(self):
        self.plants[0]['interval_days']=2.5
        result=self.run_model([self.event('water',100)])
        self.assertEqual(result['next_due'][1],'2026-11-10')

    def test_past_has_no_assumed_watering(self):
        result=self.run_model(start=self.today-timedelta(days=3),days=4)
        self.assertTrue(result['days'][0]['items'][0]['due'])
        self.assertTrue(result['days'][3]['items'][0]['due'])
        self.assertTrue(all(not d['events'] for d in result['days']))

    def test_friday_reference_starts_new_cycle_without_liters(self):
        event={**self.event('water',None,-1),'basis':'cycle_reference','time_min':20,'time_max':30}
        result=self.run_model([event])
        self.assertEqual(result['next_due'][1],'2026-11-10')
        friday=self.run_model([event],start=date(2026,11,6))['days'][0]
        self.assertTrue(friday['items'][0]['cycle_confirmed'])
        self.assertEqual(friday['items'][0]['watered_l'],0)
        self.assertIsNone(friday['events'][0]['amount'])

    def test_friday_reference_does_not_become_partial_after_volume_edit(self):
        event={**self.event('water',None,-1),'basis':'cycle_reference'}
        original=self.run_model([event])['next_due']
        self.plants[0]['volume_l']=250
        self.assertEqual(self.run_model([event])['next_due'],original)

    def test_rain_still_postpones_cycle_after_friday_reference(self):
        reference={**self.event('water',None,-1),'basis':'cycle_reference'}
        result=self.run_model([reference,self.event('rain',3.125)])
        self.assertEqual(result['next_due'][1],'2026-11-11')

    def test_unknown_rain_marks_uncertainty_without_inventing_postponement(self):
        reference={**self.event('water',None,-1),'basis':'cycle_reference'}
        unknown={**self.event('rain',None),'basis':'rain_observation'}
        baseline=self.run_model([reference])
        observed=self.run_model([reference,unknown])
        self.assertEqual(observed['next_due'],baseline['next_due'])
        self.assertTrue(observed['days'][0]['rain_unknown'])
        self.assertTrue(observed['days'][0]['items'][0]['rain_uncertain'])
        self.assertEqual(observed['days'][0]['items'][0]['rain_credit_l'],0)
        self.assertFalse(baseline['days'][0]['items'][0]['rain_uncertain'])

    def test_new_full_watering_clears_previous_unknown_rain_uncertainty(self):
        unknown={**self.event('rain',None,-1),'basis':'rain_observation'}
        observed=self.run_model([unknown,self.event('water',100)])
        self.assertFalse(observed['days'][0]['items'][0]['rain_uncertain'])


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.previous_db=server.DB
        server.DB=Path(cls.temp.name)/'test.sqlite3'
        server.initialize()
        cls.http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.thread.start()
        cls.url=f'http://127.0.0.1:{cls.http.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        server.DB=cls.previous_db;cls.temp.cleanup()

    def setUp(self):
        with server.connect() as db:
            db.execute('DELETE FROM events')
            db.execute('DELETE FROM unwatered_days')
            db.execute('UPDATE settings SET flow_lpm=NULL,rain_efficiency=0.8 WHERE id=1')

    def request(self,path,payload=None,origin=None):
        headers={'Content-Type':'application/json'}
        if origin: headers['Origin']=origin
        req=Request(self.url+path,data=json.dumps(payload).encode() if payload is not None else None,headers=headers)
        try:
            with urlopen(req) as response:
                return response.status,response.read()
        except HTTPError as error:
            with error:
                return error.code,error.read()

    def test_initial_state_and_html(self):
        status,raw=self.request('/api/state')
        state=json.loads(raw)
        self.assertEqual(status,200)
        self.assertEqual(len(state['plants']),4)
        self.assertEqual(state['events'],[])
        self.assertIsNone(state['settings']['flow_lpm'])
        self.assertEqual(state['settings']['effective_flow_lpm'],10)
        self.assertTrue(state['settings']['flow_estimated'])
        self.assertIn(b'Pomar',self.request('/')[1])

    def test_duplicate_rain_replaces_daily_total_and_delete_restores(self):
        base={'date':date.today().isoformat(),'kind':'rain','amount':10}
        self.assertEqual(self.request('/api/events',base)[0],200)
        self.assertEqual(self.request('/api/events',{**base,'amount':20})[0],200)
        state=json.loads(self.request('/api/state')[1])
        self.assertEqual(len(state['events']),1)
        self.assertEqual(state['events'][0]['amount'],20)
        self.request('/api/events/delete',{'id':state['events'][0]['id']})
        self.assertEqual(json.loads(self.request('/api/state')[1])['events'],[])

    def test_future_and_nonfinite_and_unknown_plant_rejected(self):
        event={'date':date.today().isoformat(),'kind':'water','plant_id':1,'amount':60}
        for changes in [{'date':(date.today()+timedelta(days=1)).isoformat()}, {'amount':float('nan')}, {'amount':-5}, {'plant_id':999}]:
            self.assertEqual(self.request('/api/events',{**event,**changes})[0],400)

    def test_other_website_cannot_mutate(self):
        self.assertEqual(self.request('/api/calibrated',{},'https://example.com')[0],403)

    def test_no_water_flag_blocks_manual_water_until_unmarked(self):
        mark={'date':date.today().isoformat(),'flag':'no_water','enabled':True}
        water={'date':mark['date'],'kind':'water','plant_id':1,'amount':20}
        self.assertEqual(self.request('/api/route/day-status',mark)[0],200)
        state=json.loads(self.request('/api/state')[1])
        self.assertTrue(state['current']['no_water'])
        self.assertEqual(self.request('/api/events',water)[0],400)
        self.assertEqual(self.request('/api/route/day-status',{**mark,'enabled':False})[0],200)
        self.assertEqual(self.request('/api/events',water)[0],200)

    def test_backup_can_recreate_data(self):
        self.request('/api/events',{'date':date.today().isoformat(),'kind':'water','plant_id':1,'amount':42,'notes':'teste de backup'})
        status,raw=self.request('/api/backup')
        self.assertEqual(status,200)
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(raw.decode())
            self.assertEqual(db.execute('SELECT amount FROM events').fetchone()[0],42)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM plants').fetchone()[0],4)

    def test_seed_is_idempotent_preserves_edits(self):
        with server.connect() as db:
            db.execute('UPDATE plants SET volume_l=123 WHERE id=1')
        server.initialize()
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT volume_l FROM plants WHERE id=1').fetchone()[0],123)
            db.execute('UPDATE plants SET volume_l=60 WHERE id=1')

    def test_api_accepts_reference_preserving_time_range_without_liters(self):
        payload={'kind':'water','basis':'cycle_reference','plant_id':4,
                 'date':date.today().isoformat(),'time_min':20,'time_max':30}
        self.assertEqual(self.request('/api/events',payload)[0],200)
        state=json.loads(self.request('/api/state')[1])
        e=state['events'][0]
        self.assertIsNone(e['amount'])
        self.assertIsNone(e['flow_lpm'])
        self.assertEqual((e['time_min'],e['time_max']),(20,30))
        self.assertTrue(state['current']['items'][3]['cycle_confirmed'])
        self.assertFalse(state['current']['items'][3]['due'])

    def test_rain_cannot_be_unknown_volume_reference(self):
        payload={'kind':'rain','basis':'cycle_reference','date':date.today().isoformat()}
        self.assertEqual(self.request('/api/events',payload)[0],400)

    def test_unknown_rain_can_be_replaced_with_measured_total(self):
        payload={'kind':'rain','basis':'rain_observation','date':date.today().isoformat(),'notes':'madrugada sem medida'}
        self.assertEqual(self.request('/api/events',payload)[0],200)
        state=json.loads(self.request('/api/state')[1])
        self.assertIsNone(state['events'][0]['amount'])
        self.assertTrue(state['current']['rain_unknown'])
        payload.update(basis='quantity',amount=15)
        self.assertEqual(self.request('/api/events',payload)[0],200)
        state=json.loads(self.request('/api/state')[1])
        self.assertEqual(len(state['events']),1)
        self.assertEqual(state['events'][0]['amount'],15)
        self.assertFalse(state['current']['rain_unknown'])

    def test_default_and_measured_flow_keep_historical_times_untouched(self):
        reference={'kind':'water','basis':'cycle_reference','plant_id':4,
                   'date':date.today().isoformat(),'time_min':20,'time_max':30}
        self.request('/api/events',reference)
        original=json.loads(self.request('/api/state')[1])
        self.assertEqual(self.request('/api/settings',{'flow_lpm':20,'rain_efficiency':0.8})[0],200)
        measured=json.loads(self.request('/api/state')[1])
        self.assertFalse(measured['settings']['flow_estimated'])
        self.assertEqual(measured['settings']['effective_flow_lpm'],20)
        self.assertEqual(measured['events'],original['events'])
        self.assertEqual(measured['next_due'],original['next_due'])
        self.assertEqual(self.request('/api/settings',{'flow_lpm':None,'rain_efficiency':0.8})[0],200)
        restored=json.loads(self.request('/api/state')[1])
        self.assertTrue(restored['settings']['flow_estimated'])
        self.assertEqual(restored['settings']['effective_flow_lpm'],10)
        self.assertEqual(restored['events'],original['events'])


class MigrationTests(unittest.TestCase):
    def test_v3_preserves_friday_cycle_reference(self):
        with closing(sqlite3.connect(':memory:')) as db:
            old_schema=(server.ROOT/'schema.sql').read_text().replace(
                "('quantity', 'cycle_reference', 'rain_observation')", "('quantity', 'cycle_reference')").replace(
                " OR\n          (basis = 'rain_observation' AND kind = 'rain' AND amount IS NULL)", '')
            db.executescript(old_schema)
            db.execute("INSERT INTO events(date,kind,plant_id,basis,time_min,time_max) VALUES('2026-11-06','water',4,'cycle_reference',20,30)")
            db.commit()
            db.executescript((server.ROOT/'migrate_v3.sql').read_text())
            self.assertEqual(db.execute('SELECT basis,amount,time_min,time_max FROM events').fetchone(),('cycle_reference',None,20,30))
            db.execute("INSERT INTO events(date,kind,basis) VALUES('2026-11-07','rain','rain_observation')")
            self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0],2)

    def test_v1_migration_preserves_existing_records_and_allows_null_reference(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript('''
                CREATE TABLE plants(id INTEGER PRIMARY KEY);
                INSERT INTO plants VALUES(1);
                CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT,date TEXT,kind TEXT,
                  plant_id INTEGER,amount REAL NOT NULL,flow_lpm REAL,notes TEXT,created_at TEXT);
                INSERT INTO events VALUES(7,'2026-11-05','water',1,42,10,'original','2026-11-05');
                CREATE INDEX events_date ON events(date);
                CREATE UNIQUE INDEX one_rain_per_day ON events(date) WHERE kind='rain';
            ''')
            db.executescript((server.ROOT/'migrate_v2.sql').read_text())
            self.assertEqual(db.execute('SELECT id,amount,notes,basis FROM events').fetchone(),(7,42,'original','quantity'))
            db.execute("INSERT INTO events(date,kind,plant_id,basis) VALUES('2026-11-06','water',1,'cycle_reference')")
            self.assertIsNone(db.execute('SELECT amount FROM events WHERE id=8').fetchone()[0])


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.previous_root=restaurar.ROOT
        restaurar.ROOT=Path(self.temp.name)
        self.data=restaurar.ROOT/'data'
        self.data.mkdir()
        self.target=self.data/'pomar.sqlite3'
        self.target.write_bytes(b'banco anterior preservado')

    def tearDown(self):
        restaurar.ROOT=self.previous_root
        self.temp.cleanup()

    def test_restore_valid_dump_preserves_previous_database(self):
        source=restaurar.ROOT/'backup.sql'
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript((server.ROOT/'schema.sql').read_text())
            db.execute("INSERT INTO events(date,kind,plant_id,amount) VALUES('2026-11-01','water',1,42)")
            source.write_text('\n'.join(db.iterdump()))
        restaurar.restore(source)
        with closing(sqlite3.connect(self.target)) as db:
            self.assertEqual(db.execute('SELECT amount FROM events').fetchone()[0],42)
        preserved=list(self.data.glob('antes-restauracao-*'))
        self.assertEqual(len(preserved),1)
        self.assertEqual(preserved[0].read_bytes(),b'banco anterior preservado')

    def test_invalid_dump_does_not_replace_existing_database(self):
        source=restaurar.ROOT/'invalido.sql'
        source.write_text('CREATE TABLE errada (id INTEGER);')
        with self.assertRaises(sqlite3.OperationalError):
            restaurar.restore(source)
        self.assertEqual(self.target.read_bytes(),b'banco anterior preservado')


if __name__=='__main__':
    unittest.main()
