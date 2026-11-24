"""Regas registradas na virada do dia e hipóteses da projeção."""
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


class WateringDayTransitionTests(unittest.TestCase):
    def setUp(self):
        self.day=date(2026,11,10)
        self.tomorrow=self.day+timedelta(days=1)
        self.m=sample()
        self.m['irrigation']['distribution']='uniform'
        self.m.update(width=10,height=6)
        self.m['items'].append(dict(self.m['items'][0],id='c1',treeNo=2,x=7.5))

    def build(self,day,today,mode='nine',records=(),events=(),skips=()):
        return build_plan(self.m,[],{},events,records,.8,day,today,mode=mode,max_stops=2,
                          skipped_dates=skips)

    def records(self,plan,points):
        return [{'date':plan['date'],'point':p,'config':plan['config'],'flow':plan['flow'],
                 'due_ids':[r['id'] for r in plan['reports'] if r['due']]}
                for p in points]

    def test_projection_credits_suggestions_until_the_date_arrives(self):
        for mode in ('uniform','nine'):
            with self.subTest(mode=mode):
                forecast=self.build(self.tomorrow,self.day,mode)
                arrived=self.build(self.tomorrow,self.tomorrow,mode)
                skipped=self.build(self.tomorrow,self.tomorrow,mode,skips=[str(self.day)])
                self.assertTrue(forecast['forecast'])
                self.assertEqual(arrived['due_count'],2)
                self.assertLess(forecast['due_count'],arrived['due_count'])
                self.assertEqual(arrived['reports'],skipped['reports'])
                self.assertEqual(arrived['points'],skipped['points'])

    def test_only_confirmed_stops_reduce_the_next_days_balance(self):
        for mode in ('uniform','nine'):
            with self.subTest(mode=mode):
                initial=self.build(self.day,self.day,mode)
                self.assertEqual(len(initial['points']),2)
                actual=self.records(initial,initial['points'][:1])
                unrecorded=self.build(self.tomorrow,self.tomorrow,mode)
                partial=self.build(self.tomorrow,self.tomorrow,mode,records=actual)
                full=self.build(self.tomorrow,self.tomorrow,mode,
                                records=self.records(initial,initial['points']))

                self.assertEqual((unrecorded['due_count'],partial['due_count'],full['due_count']),(2,1,0))
                history=self.build(self.day,self.tomorrow,mode,records=actual)
                self.assertTrue(history['historical'])
                self.assertEqual(history['completed'],actual)
                self.assertEqual(len(history['points']),1)
                if mode=='nine':
                    self.assertEqual(history['remaining_stops'],1)

    def test_full_rain_still_replenishes_the_cycle(self):
        rain={'date':str(self.day),'kind':'rain','basis':'rain_cycle_reference','amount':None}
        for mode in ('uniform','nine'):
            with self.subTest(mode=mode):
                with_rain=self.build(self.tomorrow,self.tomorrow,mode,events=[rain])
                both=self.build(self.tomorrow,self.tomorrow,mode,events=[rain],skips=[str(self.day)])
                self.assertEqual(with_rain['due_count'],0)
                self.assertEqual(with_rain['reports'],both['reports'])
                self.assertEqual(with_rain['points'],both['points'])
                self.assertEqual(self.build(self.day,self.tomorrow,mode,events=[rain])['minutes'],0)


class WateringPolicyApiTests(unittest.TestCase):
    def test_existing_database_retires_the_automatic_policy_and_invalidates_old_plans(self):
        original_db=server.DB
        with tempfile.TemporaryDirectory() as tmp:
            try:
                server.DB=Path(tmp)/'test.sqlite3'
                server.initialize()
                today=date.today()
                past=today-timedelta(days=1)
                with server.connect() as db:
                    policy=planner_api.route_policy(db)
                    self.assertNotIn('assume_completed_from',policy)
                    db.execute("UPDATE project_documents SET content=? WHERE key='route_policy'",
                               (json.dumps(policy | {'assume_completed_from':str(past)}),))
                    old_basis=planner_api.basis_token(db)
                server.initialize()
                with server.connect() as db:
                    self.assertEqual(planner_api.route_policy(db),policy)
                    self.assertNotEqual(planner_api.basis_token(db),old_basis)
                    mapped=sample()
                    mapped['irrigation']['distribution']='uniform'
                    db.execute("UPDATE project_documents SET content=? WHERE key='map'",(json.dumps(mapped),))

                    def post(route,payload):
                        return planner_api.post('/api/route/'+route,payload,db,server.number)

                    current=post('build',{'date':str(today),'mode':'nine'})
                    self.assertEqual(current['algorithm'],ALGORITHM_VERSION)
                    self.assertTrue(current['points'])
                    historical=post('build',{'date':str(past),'mode':'nine'})
                    self.assertEqual(historical['algorithm'],PREVIOUS_ALGORITHM_VERSION)
                    self.assertTrue(historical['historical'])
                    self.assertEqual(historical['completed'],[])
                    post('day-status',{'date':str(past),'flag':'no_water','enabled':True})
                    skipped=post('build',{'date':str(today),'mode':'nine'})
                    self.assertEqual(skipped['reports'],current['reports'])
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0],0)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0],0)
            finally:
                server.DB=original_db
