"""Correções diárias persistentes: histórico, desfazer e projeção do dia seguinte."""
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import day_corrections
import planner_api
import server
from map_store import validate_map
from test_planner import sample


class DayCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.old_db=server.DB
        server.DB=Path(self.temp.name)/'corrections.sqlite3'
        server.initialize()
        self.today=date.today()
        mapped=sample();mapped['version']=1
        mapped['irrigation'].update(distribution='uniform',showHeat=True)
        with server.connect() as db:
            db.execute("UPDATE project_documents SET content=? WHERE key='map'",(json.dumps(validate_map(mapped)),))
        self.initial=self.build()
        point=self.initial['points'][0]
        self.post('confirm',{'run_id':self.initial['id'],'point_id':point['id'],'minutes':8})
        self.original=self.rows()

    def tearDown(self):
        server.DB=self.old_db
        self.temp.cleanup()

    def post(self,route,payload=None):
        payload=dict(payload or {})
        with server.connect() as db:
            if route in ('correct-day','undo-correction'):
                payload.setdefault('date',str(self.today))
                payload.setdefault('basis_token',planner_api.basis_token(db))
            return planner_api.post('/api/route/'+route,payload,db,server.number)

    def build(self,day=None,mode='nine'):
        return self.post('build',{'date':str(day or self.today),'mode':mode})

    def rows(self):
        with server.connect() as db:
            return {r['id']:dict(r) for r in db.execute('SELECT * FROM sprinkler_done ORDER BY id')}

    def add_record(self,key,day=None,flow=5.,radius=.8):
        original=next(iter(self.original.values()))
        record=json.loads(original['content'])
        record['point'].update(id=key,x=3.75,y=2.25,minutes=3)
        record['date']=str(day or self.today)
        record['flow']=flow;record['config'].update(flow=flow,radius=radius)
        with server.connect() as db:
            cursor=db.execute('INSERT INTO sprinkler_done(run_id,point_id,date,content) VALUES(?,?,?,?)',
                              (original['run_id'],key,record['date'],json.dumps(record)))
            return cursor.lastrowid

    def test_correction_is_day_scoped_preserves_times_and_invalidates_old_plan(self):
        self.add_record('mixed')
        other_id=self.add_record('yesterday',self.today-timedelta(days=1))
        before=self.rows()
        self.post('sprinkler',{'radius_cm':200,'flow_lpm':7.5})
        pending=self.build()
        c=pending['day_correction']
        self.assertEqual((c['record_count'],c['different_count']),(2,2))
        self.assertEqual(c['liters_after'],82.5)
        with server.connect() as db:
            documents=[tuple(r) for r in db.execute('SELECT * FROM project_documents ORDER BY key')]
        applied=self.post('correct-day',{'basis_token':pending['basis_token']})
        self.assertEqual(applied['changed'],2)
        after=self.rows()
        self.assertEqual(before.keys(),after.keys())
        self.assertEqual(after[other_id],before[other_id])
        for key,row in after.items():
            if key==other_id:continue
            old=json.loads(before[key]['content']);new=json.loads(row['content'])
            self.assertEqual(new['point'],old['point'])
            self.assertEqual((new['config']['radius'],new['flow'],new['config']['flow']),(2,7.5,7.5))
            self.assertEqual((row['run_id'],row['point_id'],row['date']),
                             (before[key]['run_id'],before[key]['point_id'],before[key]['date']))
        with self.assertRaisesRegex(ValueError,'Recalcule'):
            self.post('confirm',{'run_id':pending['id'],'point_id':'stale','minutes':1})
        with server.connect() as db:
            self.assertEqual(documents,[tuple(r) for r in db.execute('SELECT * FROM project_documents ORDER BY key')])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0],0)
        corrected=self.build()
        self.assertEqual(corrected['completed_stops'],2)
        self.assertEqual(corrected['day_correction']['different_count'],0)
        self.assertEqual(corrected['day_correction']['undo_id'],applied['correction_id'])
        self.assertEqual(self.post('correct-day')['changed'],0)
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sprinkler_corrections').fetchone()[0],1)

    def test_corrected_records_feed_tomorrow_preview_and_actual_day(self):
        self.post('sprinkler',{'radius_cm':200,'flow_lpm':7.5})
        before=self.build()
        self.post('correct-day')
        after=self.build()
        self.assertNotEqual(before['reports'][0]['required_l'],after['reports'][0]['required_l'])
        tomorrow=self.today+timedelta(days=1)
        class Tomorrow(date):
            @classmethod
            def today(cls):return tomorrow
        for mode in ('nine','uniform'):
            with self.subTest(mode=mode):
                preview=self.build(tomorrow,mode)
                with patch('planner_api.date',Tomorrow),patch('planner.date',Tomorrow):
                    arrived=self.build(tomorrow,mode)
                # Na projeção, a parada complementar cobre a dose pendente.
                # Ao chegar o dia, só a parada confirmada e corrigida entra no saldo.
                self.assertEqual(preview['due_count'],0)
                self.assertEqual(arrived['due_count'],1)
                self.assertTrue(arrived['points'])
        original=json.loads(next(iter(self.original.values()))['content'])
        corrected=json.loads(next(iter(self.rows().values()))['content'])
        self.assertEqual(original['point'],corrected['point'])
        self.assertEqual(corrected['flow'],7.5)

    def test_undo_survives_restart_and_restores_exact_original_profiles(self):
        self.add_record('mixed')
        before=self.rows()
        self.post('sprinkler',{'radius_cm':200,'flow_lpm':7.5})
        applied=self.post('correct-day')
        server.initialize()
        self.assertEqual(self.build()['day_correction']['undo_id'],applied['correction_id'])
        self.post('sprinkler',{'radius_cm':180,'flow_lpm':6})
        undone=self.post('undo-correction',{'correction_id':applied['correction_id']})
        self.assertEqual(undone['restored'],2)
        self.assertEqual(self.rows(),before)
        self.assertEqual(self.build()['config']['radius'],1.8)
        self.assertEqual(self.build()['flow'],6)
        with server.connect() as db:
            self.assertIsNotNone(db.execute('SELECT undone_at FROM sprinkler_corrections').fetchone()[0])

    def test_multiple_corrections_undo_in_reverse_order(self):
        self.post('sprinkler',{'flow_lpm':7.5})
        first=self.post('correct-day');first_rows=self.rows()
        self.post('sprinkler',{'radius_cm':200,'flow_lpm':6})
        second=self.post('correct-day');second_rows=self.rows()
        with self.assertRaisesRegex(ValueError,'mais recente'):
            self.post('undo-correction',{'correction_id':first['correction_id']})
        self.assertEqual(self.rows(),second_rows)
        self.post('undo-correction',{'correction_id':second['correction_id']})
        self.assertEqual(self.rows(),first_rows)
        self.post('undo-correction',{'correction_id':first['correction_id']})
        self.assertEqual(self.rows(),self.original)

    def test_undo_preserves_new_records_and_does_not_recreate_deleted_ones(self):
        retained=self.add_record('retained');before=self.rows()
        self.post('sprinkler',{'flow_lpm':7.5})
        applied=self.post('correct-day')
        self.post('undo',{'id':next(iter(self.original))})
        added=self.add_record('added-after-correction')
        added_row=self.rows()[added]
        result=self.post('undo-correction',{'correction_id':applied['correction_id']})
        self.assertEqual(result['restored'],1)
        after=self.rows()
        self.assertNotIn(next(iter(self.original)),after)
        self.assertEqual(after[retained],before[retained])
        self.assertEqual(after[added],added_row)

    def test_invalid_dates_stale_preview_and_conflicting_undo_do_not_write(self):
        before=self.rows()
        for day in (self.today+timedelta(days=1),date(1999,12,31)):
            with self.assertRaises(ValueError):self.post('correct-day',{'date':str(day)})
        with self.assertRaises(ValueError):self.post('correct-day',{'date':str(self.today-timedelta(days=2))})
        with self.assertRaises(ValueError):self.post('correct-day',{'basis_token':'outdated'})
        self.assertEqual(self.rows(),before)
        self.add_record('second')
        self.post('sprinkler',{'flow_lpm':7.5})
        applied=self.post('correct-day')
        with server.connect() as db:
            row=db.execute('SELECT id,content FROM sprinkler_done ORDER BY id DESC LIMIT 1').fetchone()
            changed=json.loads(row['content']);changed['point']['minutes']=11
            db.execute('UPDATE sprinkler_done SET content=? WHERE id=?',(json.dumps(changed),row['id']))
        conflicted=self.rows()
        with self.assertRaisesRegex(ValueError,'mudou'):
            self.post('undo-correction',{'correction_id':applied['correction_id']})
        self.assertEqual(self.rows(),conflicted)
        with server.connect() as db:
            self.assertIsNone(db.execute('SELECT undone_at FROM sprinkler_corrections').fetchone()[0])

    def test_backup_carries_correction_and_undo_history(self):
        self.post('sprinkler',{'flow_lpm':7.5})
        applied=self.post('correct-day')
        with server.connect() as db:dump='\n'.join(db.iterdump())
        restored=sqlite3.connect(':memory:');restored.row_factory=sqlite3.Row
        try:
            restored.executescript(dump)
            with restored:day_corrections.undo(restored,str(self.today),applied['correction_id'])
            self.assertEqual([dict(r) for r in restored.execute('SELECT * FROM sprinkler_done')],list(self.original.values()))
        finally:restored.close()

    def test_past_days_can_be_corrected_independently(self):
        yesterday=self.today-timedelta(days=1)
        previous=self.add_record('past',yesterday)
        today=self.rows()[next(iter(self.original))]
        self.post('sprinkler',{'radius_cm':200,'flow_lpm':7.5})
        self.post('correct-day',{'date':str(yesterday)})
        rows=self.rows()
        self.assertEqual(rows[next(iter(self.original))],today)
        self.assertEqual(json.loads(rows[previous]['content'])['flow'],7.5)
        self.assertIsNotNone(self.build(yesterday)['day_correction']['undo_id'])
        self.assertIsNone(self.build()['day_correction']['undo_id'])


if __name__=='__main__':unittest.main()
