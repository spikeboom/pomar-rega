import copy
from datetime import date, timedelta
import json
import math
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from planner import build_plan, targets_for, density
from limited_planner import PlantPlanner, DEFAULT_MAX_STOPS, ALGORITHM_VERSION, dose_indicator
from test_planner import sample
import planner_api
import server


def orchard():
    m=sample();m.update(width=20,height=15)
    m['irrigation']={'radius':1.43,'flow':600/53,'distribution':'uniform'}
    m['items']=[dict(m['items'][0],id=f'c{i}',treeNo=i+1,x=2.5+5*(i%4),y=2.5+5*(i//4)) for i in range(12)]
    return m


class LimitedPlannerTests(unittest.TestCase):
    def setUp(self):
        self.today=date(2026,11,9)
        self.m=sample();self.m['irrigation']['distribution']='uniform'

    def build(self,m=None,records=(),events=(),day=None,mode='nine',skips=(),max_stops=None):
        return build_plan(m or self.m,[],{},events,records,.8,day or self.today,self.today,skipped_dates=skips,mode=mode,max_stops=max_stops)

    def test_dose_indicator_does_not_confuse_concentration_with_excess(self):
        # 96 L num trecho pequeno continuam sendo 96% da dose de 100 L.
        indicator=dose_indicator(100,96)
        self.assertEqual(indicator,{'dose_percent':96.,'dose_status':'near','excess_l':0.})
        # O crédito se limita a 100 L, mas o indicador precisa revelar os 20 L a mais.
        indicator=dose_indicator(100,120)
        self.assertEqual(indicator,{'dose_percent':120.,'dose_status':'excess','excess_l':20.})
        self.assertEqual(dose_indicator(100,100)['dose_status'],'met')
        self.assertEqual(dose_indicator(100,100.1)['dose_status'],'excess')
        self.assertEqual(dose_indicator(100,20)['dose_status'],'low')
        self.assertEqual(dose_indicator(0,0)['dose_status'],'no_need')
        self.assertEqual(dose_indicator(0,5),{'dose_percent':None,'dose_status':'excess','excess_l':5.})

    def test_reports_compare_uncapped_allocations_and_keep_soil_limits_separate(self):
        plan=self.build(orchard())
        for r in plan['reports']:
            self.assertAlmostEqual(r['applied_l'],r['credited_l']+r['excess_l'],delta=.11)
            self.assertEqual(r['dose_percent'],round(100*r['applied_l']/r['required_l'],1))
            self.assertEqual(r['dose_status']=='excess',r['excess_l']>0)
        for c in plan['coverage_cells']:
            self.assertFalse(c['over_limit'])
            self.assertLessEqual(c['limit_percent'],100)

    def test_partial_area_can_repay_dose_but_tiny_patch_cannot(self):
        model=PlantPlanner(self.m,targets_for(self.m,[],{}),resolution=.1,candidates=False)
        tid='c0';indices=model.indices[tid];volume=model.balance[tid]
        # Um pouco mais da metade, para respeitar a discretização da borda circular.
        subset=indices[:math.ceil(len(indices)*.55)]
        depths=[0.]*len(model.cells)
        for k in subset:depths[k]=volume/(len(subset)*model.step**2)
        self.assertTrue(all(depths[k]<=model.headroom[k] for k in subset))
        model.credit_depths(depths)
        self.assertAlmostEqual(model.balance[tid],0.,places=6)
        self.assertLess(len(subset),len(indices))
        model=PlantPlanner(self.m,targets_for(self.m,[],{}),resolution=.1,candidates=False)
        depths=[0.]*len(model.cells);depths[indices[0]]=10000
        model.credit_depths(depths)
        self.assertGreater(model.balance[tid],.99*volume)

    def test_shared_water_is_divided_not_credited_twice(self):
        self.m['items'].append(dict(self.m['items'][0],id='c1',treeNo=2))
        model=PlantPlanner(self.m,targets_for(self.m,[],{}),candidates=False)
        before=sum(model.balance.values())
        model.credit_depths([1.]*len(model.cells))
        credited=before-sum(model.balance.values())
        physical=len(model.indices['c0'])*model.step**2
        self.assertAlmostEqual(credited,physical)
        self.assertAlmostEqual(model.balance['c0'],model.balance['c1'])

    def test_pending_remains_eligible_and_debt_is_capped(self):
        model=PlantPlanner(self.m,targets_for(self.m,[],{}),candidates=False)
        model.balance['c0']=20
        model.advance()
        self.assertLess(model.balance['c0'],.9*model.by_id['c0']['volume_l'])
        self.assertIn('c0',model.due_ids())
        for _ in range(100):model.advance()
        self.assertEqual(model.balance['c0'],model.by_id['c0']['volume_l'])
        model.full_rain()
        self.assertEqual(model.due_ids(),set())

    def test_limited_route_prioritizes_at_least_one_complete_dose(self):
        m=self.m
        m.update(width=7,height=5)
        m['irrigation']['radius']=1.2
        m['items'][0]['x']=1.5
        m['items'].append(dict(m['items'][0],id='c1',treeNo=2,x=3.))
        overrides={tid:{'volume_l':50,'area_m2':5,'interval_days':4} for tid in ('c0','c1')}

        def build(day, cutoff):
            return build_plan(m,[],overrides,[],[],.8,day,self.today,mode='nine',max_stops=2,
                              complete_dose_from=cutoff)

        old=build(self.today,self.today+timedelta(days=1))
        new=build(self.today,self.today)
        self.assertTrue(all(0<r['coverage']<97 for r in old['reports']))
        self.assertTrue(any(r['coverage']>=97 for r in new['reports']))
        self.assertTrue(any(0<r['coverage']<97 for r in new['reports']))
        tomorrow=build(self.today+timedelta(days=1),self.today)
        for first, next_day in zip(new['reports'],tomorrow['reports']):
            self.assertEqual(next_day['due'],first['coverage']<97)

    def test_completed_dose_starts_a_full_interval_after_partial_application(self):
        for interval in (4, 60):
            with self.subTest(interval=interval):
                targets=targets_for(self.m,[],{'c0':{'volume_l':100,'interval_days':interval}})
                model=PlantPlanner(self.m,targets,candidates=False)
                model.balance['c0']=20.
                model.settle()
                self.assertIn('c0',model.due_ids())
                model.advance()
                self.assertIn('c0',model.due_ids())
                model.balance['c0']=2.
                model.settle()
                for _ in range(interval-1):
                    model.advance()
                    self.assertNotIn('c0',model.due_ids())
                model.advance()
                self.assertIn('c0',model.due_ids())
                self.assertAlmostEqual(model.balance['c0'],100.)

    def test_nine_stop_limit_and_unserved_plants_receive_next_day(self):
        m=orchard()
        first=self.build(m)
        self.assertEqual(len(first['points']),DEFAULT_MAX_STOPS)
        unserved={r['id'] for r in first['reports'] if r['credited_l']==0}
        self.assertTrue(unserved)
        tomorrow=self.build(m,day=self.today+timedelta(days=1))
        self.assertLessEqual(len(tomorrow['points']),DEFAULT_MAX_STOPS)
        supplied={r['id'] for r in tomorrow['reports'] if r['credited_l']>0}
        self.assertTrue(unserved<=supplied)
        self.assertGreater(first['pending_l'],0)
        self.assertLessEqual(sum(r['credited_l'] for r in first['reports']),first['liters']*1.01)

    def test_confirmed_stops_consume_quota_and_local_water_budget(self):
        m=orchard();first=self.build(m)
        record={'date':str(self.today),'point':first['points'][0],'config':first['config'],'flow':first['flow']}
        next_plan=self.build(m,records=[record])
        self.assertEqual(next_plan['remaining_stops'],8)
        self.assertLessEqual(len(next_plan['points']),8)
        self.assertNotIn((record['point']['x'],record['point']['y']),[(p['x'],p['y']) for p in next_plan['points']])
        model=PlantPlanner(m,targets_for(m,[],{}),resolution=.1,candidates=False)
        model.water([record['point']],record['config'],record['flow'])
        for k,(x,y) in enumerate(model.cells):
            added=sum(model.flow*density(math.hypot(x-p['x'],y-p['y']),p['minutes'],model.config) for p in next_plan['points'])
            self.assertLessEqual(added,model.headroom[k]+1e-7)
        records=[dict(record,point=dict(p,minutes=.5)) for p in first['points']]
        exhausted=self.build(m,records=records)
        self.assertEqual(exhausted['points'],[])
        self.assertEqual(exhausted['remaining_stops'],0)
        self.assertGreater(exhausted['pending_l'],0)

    def test_configurable_limit_defaults_to_nine_and_applies_to_future_days(self):
        m=orchard()
        default=self.build(m)
        self.assertEqual(default,self.build(m,max_stops=9))
        small=self.build(m,max_stops=3)
        large=self.build(m,max_stops=12)
        self.assertEqual(len(small['points']),3)
        self.assertEqual(len(large['points']),12)
        self.assertGreater(small['pending_l'],large['pending_l'])
        tomorrow=self.build(m,day=self.today+timedelta(days=1),max_stops=3)
        self.assertEqual(tomorrow['max_stops'],3)
        self.assertLessEqual(len(tomorrow['points']),3)
        self.assertEqual(self.build(mode='uniform',max_stops=1),self.build(mode='uniform'))

    def test_original_mode_and_inputs_are_preserved(self):
        original=copy.deepcopy(self.m)
        baseline=self.build(mode='uniform')
        self.build()
        again=self.build(mode='uniform')
        self.assertEqual(baseline,again)
        self.assertEqual(self.m,original)

    def test_rain_skip_history_and_future_keep_the_selected_mode(self):
        rain={'date':str(self.today),'kind':'rain','basis':'rain_cycle_reference','amount':None}
        self.assertEqual(self.build(events=[rain])['minutes'],0)
        past=self.build(day=self.today-timedelta(days=1))
        self.assertTrue(past['historical'])
        tomorrow=self.build(day=self.today+timedelta(days=1),skips=[str(self.today)])
        self.assertEqual(tomorrow['mode'],'nine')
        self.assertGreater(tomorrow['required_l'],0)
        self.assertLessEqual(len(tomorrow['points']),9)
        with self.assertRaises(ValueError):self.build(mode='invalid')


class LimitedApiTests(unittest.TestCase):
    def test_mode_is_saved_and_daily_limit_cannot_be_reset_by_recalculation(self):
        old=server.DB
        with tempfile.TemporaryDirectory() as tmp:
            try:
                server.DB=Path(tmp)/'test.sqlite3';server.initialize()
                with server.connect() as db:
                    m=sample();m['irrigation']['distribution']='uniform'
                    db.execute("UPDATE project_documents SET content=? WHERE key='map'",(json.dumps(m),))
                    def post(route,payload):return planner_api.post('/api/route/'+route,payload,db,server.number)
                    today=str(date.today())
                    normal=post('build',{'date':today})
                    self.assertEqual(normal['mode'],'uniform')
                    plan=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(plan['algorithm'],ALGORITHM_VERSION)
                    point=plan['points'][0]
                    payload={'run_id':plan['id'],'point_id':point['id'],'minutes':.5}
                    post('confirm',payload)
                    self.assertTrue(post('confirm',payload)['already_done'])
                    record=json.loads(db.execute('SELECT content FROM sprinkler_done').fetchone()[0])
                    self.assertEqual(record['mode'],'nine')
                    newer=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(newer['remaining_stops'],8)
                    for i in range(8):
                        # O modo original também conta no limite de intervenções do dia.
                        db.execute('INSERT INTO sprinkler_done(run_id,point_id,date,content) VALUES(?,?,?,?)',
                                   (normal['id'],f'outro-{i}',today,json.dumps(record|{'mode':'uniform'})))
                    with self.assertRaisesRegex(ValueError,'9 paradas'):
                        post('confirm',{'run_id':newer['id'],'point_id':'qualquer','minutes':1})
                    final=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(final['points'],[])
                    self.assertEqual(final['completed_stops'],9)
                    with self.assertRaises(ValueError):post('build',{'date':today,'mode':'invalid'})
            finally:server.DB=old

    def test_limit_is_persistent_validated_and_invalidates_previous_plans(self):
        old=server.DB
        with tempfile.TemporaryDirectory() as tmp:
            try:
                server.DB=Path(tmp)/'limit.sqlite3';server.initialize()
                with server.connect() as db:
                    self.assertEqual(planner_api.route_preferences(db)['max_stops'],9)
                    planner_api.post('/api/route/preferences',{'max_stops':4},db,server.number)
                server.initialize()
                with server.connect() as db:
                    def post(route,payload):return planner_api.post('/api/route/'+route,payload,db,server.number)
                    self.assertEqual(planner_api.route_preferences(db)['max_stops'],4)
                    db.execute("UPDATE project_documents SET content=? WHERE key='map'",(json.dumps(orchard()),))
                    basis=planner_api.basis_token(db)
                    for bad in (0,-1,51,True,2.5,'6',None):
                        with self.assertRaises(ValueError):post('preferences',{'max_stops':bad})
                    self.assertEqual(basis,planner_api.basis_token(db))
                    today=str(date.today())
                    plan=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(len(plan['points']),4)
                    self.assertEqual(plan['preferences']['max_stops'],4)
                    point=plan['points'][0]
                    post('confirm',{'run_id':plan['id'],'point_id':point['id'],'minutes':.5})
                    next_plan=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(next_plan['remaining_stops'],3)
                    post('preferences',{'max_stops':2})
                    with self.assertRaisesRegex(ValueError,'Recalcule'):
                        post('confirm',{'run_id':next_plan['id'],'point_id':next_plan['points'][0]['id'],'minutes':.5})
                    post('preferences',{'max_stops':1})
                    exhausted=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(exhausted['points'],[])
                    self.assertEqual(exhausted['remaining_stops'],0)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0],1)
                    post('preferences',{'max_stops':12})
                    record=json.loads(db.execute('SELECT content FROM sprinkler_done').fetchone()[0])
                    for i in range(8):
                        db.execute('INSERT INTO sprinkler_done(run_id,point_id,date,content) VALUES(?,?,?,?)',
                                   (plan['id'],f'extra-{i}',today,json.dumps(record)))
                    expanded=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(expanded['remaining_stops'],3)
                    # Uma décima parada pode ser confirmada com limite salvo de 12.
                    post('confirm',{'run_id':expanded['id'],'point_id':expanded['points'][0]['id'],'minutes':.5})
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0],10)
                    post('preferences',{'max_stops':5})
                    reduced=post('build',{'date':today,'mode':'nine'})
                    self.assertEqual(reduced['remaining_stops'],0)
                    self.assertEqual(reduced['completed_stops'],10)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0],10)
            finally:server.DB=old
