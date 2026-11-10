import copy
from datetime import date, timedelta
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from planner import Planner, targets_for, build_plan, density, inside
from spatial_optimizer import verify_and_trim
import planner_api
import server


def sample():
    return {'width':5,'height':5,'items':[
        {'id':'c0','type':'circle','name':'Teste','treeNo':1,'species':'Bananeira','x':2.5,'y':2.5,'w':.3,'h':.3,'rotation':0,'color':'#123456'}],
        'irrigation':{'radius':1.43,'bands':[[.21,.4],[1.07,1.43]],'contrast':3,'tau':30,'redistribute':True,'margin':.15,'flow':600/53}}


class PlannerTests(unittest.TestCase):
    def test_uniform_distribution_ignores_legacy_bands_and_preserves_radius(self):
        c=sample()['irrigation']|{'distribution':'uniform'}
        expected=20/(math.pi*1.43**2)
        for r in [0,.21,.4,.7,1.07,1.43]:
            self.assertAlmostEqual(density(r,20,c),expected)
        self.assertEqual(density(1.430001,20,c),0)
        self.assertAlmostEqual(density(.5,40,c),2*expected)
        m=sample();m['irrigation']=c
        plan=build_plan(m,[],{},[],[],.8,date.today())
        self.assertEqual(plan['config']['distribution'],'uniform')
        self.assertLessEqual(plan['peak_cycle_ratio'],1.5)

    def test_smooth_conservative_profile_and_absolute_radius(self):
        c=sample()['irrigation']
        for minutes in [1,30,180]:
            dr=c['radius']/10000
            total=sum(density((j+.5)*dr,minutes,c)*2*math.pi*(j+.5)*dr*dr for j in range(10000))
            self.assertAlmostEqual(total,minutes,places=3)
            self.assertEqual(density(1.430001,minutes,c),0)
        for boundary in [.21,.4,1.07]:
            self.assertLess(abs(density(boundary-1e-5,20,c)-density(boundary+1e-5,20,c)),.01)

    def test_shared_area_not_double_counted_and_points_avoid_structures(self):
        m=sample();t=targets_for(m,[],{})
        first=Planner(m,t).solve()
        m['items'].append({**m['items'][0],'id':'c1','treeNo':2})
        second=Planner(m,targets_for(m,[],{})).solve()
        self.assertEqual(first['minutes'],second['minutes'])
        self.assertEqual(first['points'],second['points'])
        building={'id':'r1','type':'rect','x':1,'y':1,'w':1,'h':2,'rotation':30}
        m['items'].append(building)
        plan=Planner(m,targets_for(m,[],{})).solve()
        self.assertTrue(all(not inside(p['x'],p['y'],building) for p in plan['points']))
        self.assertLessEqual(plan['peak_cycle_ratio'],1.5)
        self.assertGreater(plan['unmet_percent'],0, 'Falta restante deve ser exibida, nunca escondida')

    def test_actual_partial_application_keeps_remaining_route(self):
        m=sample();today=date(2026,11,9)
        initial=build_plan(m,[],{},[],[],.8,today,today)
        first=initial['points'][0]
        record={'date':str(today),'point':{**first,'minutes':.5},'flow':initial['flow'],'config':initial['config'],'due_ids':['c0']}
        after=build_plan(m,[],{},[],[record],.8,today,today)
        self.assertGreater(after['minutes'],0)
        full=[{'date':str(today),'point':p,'flow':initial['flow'],'config':initial['config'],'due_ids':['c0']} for p in initial['points']]
        final=build_plan(m,[],{},[],full,.8,today,today)
        self.assertLess(final['minutes'],initial['minutes'])
        all_points=initial['points']+final['points']
        target=initial['targets'][0]
        for iy in range(50):
            for ix in range(50):
                x,y=(ix+.5)*.1,(iy+.5)*.1
                if math.hypot(x-target['x'],y-target['y'])>math.sqrt(target['area_m2']/math.pi):continue
                total=sum(initial['flow']*density(math.hypot(x-p['x'],y-p['y']),p['minutes'],initial['config']) for p in all_points)
                self.assertLessEqual(total,target['target_mm']*1.5+1e-6, 'Recalcular não pode renovar o orçamento da interseção')

    def test_fine_verification_trims_overlapping_excess(self):
        m=sample();model=Planner(m,targets_for(m,[],{}),resolution=.1,candidates=False)
        supplied=[{'id':'a','x':2.5,'y':2.5,'minutes':60},
                  {'id':'b','x':2.5,'y':2.5,'minutes':60}]
        corrected,applied,removed=verify_and_trim(model,supplied)
        self.assertGreater(removed,0)
        self.assertLess(sum(p['minutes'] for p in corrected),120)
        self.assertTrue(all(v<=model.headroom[k]+1e-7 for k,v in enumerate(applied)))
        self.assertEqual(supplied[0]['minutes'],60,'Não alterar o roteiro histórico original')

    def test_future_projection_does_not_create_actual_events(self):
        m=sample();today=date(2026,11,9);events=[];records=[]
        future=build_plan(m,[],{},events,records,.8,today+timedelta(days=1),today)
        self.assertTrue(future['forecast'])
        self.assertEqual(events,[]);self.assertEqual(records,[])


class PlannerApiTests(unittest.TestCase):
    def test_record_is_idempotent_undoable_and_stale_plan_rejected(self):
        old=server.DB
        with tempfile.TemporaryDirectory() as tmp:
            try:
                server.DB=Path(tmp)/'db.sqlite3';server.initialize()
                with server.connect() as db:
                    plan=planner_api.post('/api/route/build',{'date':str(date.today())},db,server.number)
                    payload={'run_id':plan['id'],'point_id':plan['points'][0]['id'],'minutes':1}
                    outdated=dict(plan);outdated.pop('algorithm')
                    db.execute('UPDATE sprinkler_runs SET content=? WHERE id=?',(json.dumps(outdated),plan['id']))
                    with self.assertRaises(ValueError):
                        planner_api.post('/api/route/confirm',payload,db,server.number)
                    db.execute('UPDATE sprinkler_runs SET content=? WHERE id=?',(json.dumps(plan),plan['id']))
                    planner_api.post('/api/route/confirm',payload,db,server.number)
                    self.assertTrue(planner_api.post('/api/route/confirm',payload,db,server.number)['already_done'])
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0],1)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0],0)
                    if len(plan['points'])>1:
                        with self.assertRaises(ValueError):
                            planner_api.post('/api/route/confirm',{**payload,'point_id':plan['points'][1]['id']},db,server.number)
                    rid=db.execute('SELECT id FROM sprinkler_done').fetchone()[0]
                    planner_api.post('/api/route/undo',{'id':rid},db,server.number)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_done').fetchone()[0],0)
            finally:server.DB=old
