"""Passagem de dia: hipóteses explícitas, sem criar registros de rega reais."""
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from planner import build_plan
from limited_planner import ALGORITHM_VERSION, PREVIOUS_ALGORITHM_VERSION
from test_planner import sample
import planner_api
import server


class AssumedWateringTests(unittest.TestCase):
    def setUp(self):
        self.day=date(2026,11,10)
        self.m=sample()
        self.m['irrigation']['distribution']='uniform'
        self.m.update(width=10,height=6)
        self.m['items'].append(dict(self.m['items'][0],id='c1',treeNo=2,x=7.5))

    def build(self,day,today,mode='nine',records=(),events=(),skips=(),automatic=True):
        return build_plan(self.m,[],{},events,records,.8,day,today,mode=mode,max_stops=2,
                          skipped_dates=skips,assume_completed_from=self.day if automatic else None)

    def records(self,plan,points=None):
        return [{'date':plan['date'],'point':p,'config':plan['config'],'flow':plan['flow'],
                 'due_ids':[r['id'] for r in plan['reports'] if r['due']]}
                for p in (plan['points'] if points is None else points)]

    def test_future_preview_matches_next_day_without_confirmation(self):
        tomorrow=self.day+timedelta(days=1)
        for mode in ('uniform','nine'):
            with self.subTest(mode=mode):
                preview=self.build(tomorrow,self.day,mode)
                arrived=self.build(tomorrow,tomorrow,mode)
                self.assertEqual(preview['points'],arrived['points'])
                self.assertEqual(preview['reports'],arrived['reports'])
                self.assertTrue(arrived['assumed_days'])
                today=self.build(self.day,self.day,mode)
                recorded=self.build(tomorrow,tomorrow,mode,records=self.records(today),automatic=False)
                self.assertEqual(arrived['points'],recorded['points'])
                self.assertEqual(arrived['reports'],recorded['reports'])

    def test_daily_cycles_stay_consistent_after_more_than_two_months(self):
        self.m=sample();self.m['irrigation']['distribution']='uniform'
        day=self.day+timedelta(days=65)
        preview=self.build(day,day-timedelta(days=1))
        arrived=self.build(day,day)
        self.assertEqual(preview['points'],arrived['points'])
        self.assertEqual(preview['reports'],arrived['reports'])

    def test_no_water_undoes_assumption_and_full_rain_overrides_both_flags(self):
        tomorrow=self.day+timedelta(days=1)
        rain={'date':str(self.day),'kind':'rain','basis':'rain_cycle_reference','amount':None}
        for mode in ('uniform','nine'):
            with self.subTest(mode=mode):
                skipped=self.build(tomorrow,tomorrow,mode,skips=[str(self.day)])
                old_rule=self.build(tomorrow,tomorrow,mode,automatic=False)
                # A janela antiga de aquecimento desliza; compare o balanço físico,
                # sem a idade inicial da pendência, agora ancorada à ativação.
                physical=lambda plan:[{k:v for k,v in r.items() if k!='waiting_days'} for r in plan['reports']]
                self.assertEqual(physical(skipped),physical(old_rule))
                self.assertEqual(skipped['points'],old_rule['points'])
                self.assertEqual(skipped['assumed_days'],[])
                restored=self.build(tomorrow,tomorrow,mode)
                self.assertTrue(restored['assumed_days'])
                with_rain=self.build(tomorrow,tomorrow,mode,events=[rain])
                both=self.build(tomorrow,tomorrow,mode,events=[rain],skips=[str(self.day)])
                self.assertEqual(with_rain['reports'],both['reports'])
                self.assertEqual(with_rain['points'],both['points'])
                self.assertEqual(with_rain['assumed_days'],[])
                rainy_day=self.build(self.day,tomorrow,mode,events=[rain])
                self.assertEqual(rainy_day['minutes'],0)
                self.assertFalse(rainy_day['assumed_completed'])

    def test_confirmations_are_applied_once_and_consume_daily_quota(self):
        tomorrow=self.day+timedelta(days=1)
        initial=self.build(self.day,self.day)
        actual=self.records(initial,[initial['points'][0]])
        remainder=self.build(self.day,self.day,records=actual)
        self.assertLessEqual(len(remainder['points']),1)
        expected=self.build(tomorrow,tomorrow,records=actual+self.records(remainder),automatic=False)
        automatic=self.build(tomorrow,tomorrow,records=actual)
        self.assertEqual(automatic['reports'],expected['reports'])
        self.assertEqual(automatic['points'],expected['points'])
        self.assertTrue(all(d['points']<=1 for d in automatic['assumed_days']))

    def test_history_is_labelled_and_rule_does_not_backfill_before_activation(self):
        before=self.day-timedelta(days=1)
        old=self.build(before,self.day)
        self.assertFalse(old['assumed_completed'])
        self.assertEqual(old['points'],self.build(before,self.day,automatic=False)['points'])
        self.assertFalse(self.build(self.day,self.day)['assumed_completed'])
        past=self.build(self.day,self.day+timedelta(days=1))
        self.assertTrue(past['assumed_completed'])
        self.assertFalse(self.build(self.day,self.day+timedelta(days=1),skips=[str(self.day)])['assumed_completed'])
        self.assertEqual(past['completed'],[])


class AssumedApiTests(unittest.TestCase):
    def test_policy_persists_and_assumed_days_can_be_corrected_without_fake_events(self):
        original_db=server.DB
        with tempfile.TemporaryDirectory() as tmp:
            try:
                server.DB=Path(tmp)/'test.sqlite3';server.initialize()
                today=date.today();past=today-timedelta(days=1)
                with server.connect() as db:
                    self.assertEqual(planner_api.route_policy(db)['assume_completed_from'],str(today))
                    db.execute("UPDATE project_documents SET content=? WHERE key='route_policy'",
                               (json.dumps({'assume_completed_from':str(past)}),))
                server.initialize()
                with server.connect() as db:
                    self.assertEqual(planner_api.route_policy(db),
                                     {'assume_completed_from':str(past),'complete_dose_from':str(today),'variable_stops_from':str(today),'group_stops_from':str(today)})
                    m=sample();m['irrigation']['distribution']='uniform'
                    db.execute("UPDATE project_documents SET content=? WHERE key='map'",(json.dumps(m),))
                    def post(route,payload):return planner_api.post('/api/route/'+route,payload,db,server.number)
                    original=post('build',{'date':str(today),'mode':'nine'})
                    self.assertEqual(original['algorithm'],ALGORITHM_VERSION)
                    self.assertTrue(original['assumed_days'])
                    historical=post('build',{'date':str(past),'mode':'nine'})
                    self.assertEqual(historical['algorithm'],PREVIOUS_ALGORITHM_VERSION)
                    self.assertTrue(historical['assumed_completed'])
                    post('day-status',{'date':str(past),'flag':'no_water','enabled':True})
                    skipped=post('build',{'date':str(today),'mode':'nine'})
                    self.assertEqual(skipped['assumed_days'],[])
                    self.assertNotEqual(skipped['reports'],original['reports'])
                    post('day-status',{'date':str(past),'flag':'no_water','enabled':False})
                    restored=post('build',{'date':str(today),'mode':'nine'})
                    self.assertEqual(original['reports'],restored['reports'])
                    post('preferences',{'max_stops':4})
                    self.assertEqual(planner_api.route_policy(db)['assume_completed_from'],str(past))
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0],0)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0],0)
            finally:server.DB=original_db
