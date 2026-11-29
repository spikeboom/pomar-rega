from datetime import date, timedelta
import json
import uuid
import hashlib
from planner import build_plan
from spatial_optimizer import ALGORITHM_VERSION
from limited_planner import (
    ALGORITHM_VERSION as LIMITED_VERSION, DEFAULT_MAX_STOPS, DOSE_TOLERANCE,
    MAX_STOP_LIMIT, validate_max_stops,
)
from map_store import validate_map
import day_corrections


def route_preferences(db):
    row=db.execute("SELECT content FROM project_documents WHERE key='route_preferences'").fetchone()
    value=json.loads(row['content']) if row else {'max_stops':DEFAULT_MAX_STOPS}
    return {'max_stops':validate_max_stops(value['max_stops'])}


def route_policy(db):
    row=db.execute("SELECT content FROM project_documents WHERE key='route_policy'").fetchone()
    return json.loads(row['content']) if row else {}


def basis_token(db):
    data={"documents":[tuple(r) for r in db.execute("SELECT key,content,revision FROM project_documents WHERE key IN ('map','route_targets','route_preferences','route_policy') ORDER BY key")],
          "events":[tuple(r) for r in db.execute('SELECT * FROM events ORDER BY id')],
          "plants":[tuple(r) for r in db.execute('SELECT * FROM plants ORDER BY id')],
          "settings":[tuple(r) for r in db.execute('SELECT * FROM settings')],
          "day_limits":[tuple(r) for r in db.execute('SELECT date,max_stops FROM route_day_limits ORDER BY date')],
          "unwatered_days":[tuple(r) for r in db.execute('SELECT * FROM unwatered_days ORDER BY date')],
          "done":[tuple(r) for r in db.execute('SELECT id,content FROM sprinkler_done ORDER BY id')]}
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def day_status(db, day):
    rain=db.execute("SELECT basis,amount FROM events WHERE date=? AND kind='rain'",(day,)).fetchone()
    has_water=bool(db.execute("SELECT 1 FROM events WHERE date=? AND kind='water'",(day,)).fetchone()
                   or db.execute('SELECT 1 FROM sprinkler_done WHERE date=?',(day,)).fetchone())
    return {'rain_full':bool(rain and rain['basis']=='rain_cycle_reference'),
            'rain_unknown':bool(rain and rain['basis']=='rain_observation'),
            'rain_mm':rain['amount'] if rain else None,
            'no_water':bool(db.execute('SELECT 1 FROM unwatered_days WHERE date=?',(day,)).fetchone()),
            'has_watering':has_water}


def stops_deferred_to_today(db, yesterday, today, mapped):
    row = db.execute("""
        SELECT content FROM sprinkler_runs
        WHERE date=? AND json_extract(content, '$.mode')='nine'
          AND json_extract(content, '$.historical')=0
          AND json_extract(content, '$.forecast')=0
          AND COALESCE(json_extract(content, '$.day_status.no_water'), 0)=0
        ORDER BY rowid DESC LIMIT 1
    """, (yesterday,)).fetchone()
    if row is None:
        return ()
    previous = json.loads(row['content'])
    if any(previous['map'][axis] != mapped[axis] for axis in ('width', 'height')):
        return ()
    return {move['id'] for move in previous.get('grouped_stops', [])
            if move['from'] == yesterday and move['to'] == today}


def recovery_stop_limit(plan, yesterday_status):
    if (not (yesterday_status['no_water'] or yesterday_status['has_watering'])
            or plan['day_limit'] is not None or plan['max_stops'] >= MAX_STOP_LIMIT
            or plan['day_status']['no_water'] or plan['day_status']['rain_full']):
        return None
    doses = {target['id']: target['volume_l'] for target in plan['targets']}
    if any(report['due'] and report['waiting_days'] > 1
           and report['remaining_l'] > DOSE_TOLERANCE * doses[report['id']]
           for report in plan['reports']):
        return min(MAX_STOP_LIMIT, plan['max_stops'] + 2)
    return None


def post(route, payload, db, number):
    if route in ('/api/route/correct-day','/api/route/undo-correction'):
        day=date.fromisoformat(payload['date'])
        if not date(2000,1,1)<=day<=date.today():
            raise ValueError('Corrija somente dias que já chegaram, desde 2000.')
        if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
        if payload.get('basis_token')!=basis_token(db):
            raise ValueError('Os dados mudaram. Recalcule o roteiro antes de corrigir ou desfazer.')
        if route=='/api/route/undo-correction':
            return day_corrections.undo(db,day.isoformat(),payload.get('correction_id'))
        mapped=json.loads(db.execute("SELECT content FROM project_documents WHERE key='map'").fetchone()['content'])
        return day_corrections.apply(db,day.isoformat(),mapped['irrigation'])
    if route == '/api/route/sprinkler':
        updates={}
        if 'radius_cm' in payload:
            updates['radius']=number(payload['radius_cm'],10,2000,'Raio (cm)')/100
        if 'flow_lpm' in payload:
            updates['flow']=number(payload['flow_lpm'],.01,200,'Vazão (L/min)')
        if not updates:raise ValueError('Informe o raio ou a vazão do aspersor.')
        if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
        row=db.execute("SELECT content,revision FROM project_documents WHERE key='map'").fetchone()
        mapped=json.loads(row['content']); revision=row['revision']
        if any(mapped['irrigation'].get(key)!=value for key,value in updates.items()):
            mapped['irrigation'].update(updates)
            mapped=validate_map(mapped)
            db.execute("UPDATE project_documents SET content=?,revision=revision+1 WHERE key='map'",
                       (json.dumps(mapped,ensure_ascii=False,allow_nan=False),))
            revision+=1
        return {'ok':True,'radius':mapped['irrigation']['radius'],'flow':mapped['irrigation'].get('flow'),
                'revision':revision,'previous_revision':row['revision']}
    if route == '/api/route/day-limit':
        day=date.fromisoformat(payload['date'])
        if not date.today() <= day <= date.today()+timedelta(days=60):
            raise ValueError('Escolha hoje ou uma data nos próximos 60 dias.')
        limit=payload['max_stops']
        if limit is None:
            db.execute('DELETE FROM route_day_limits WHERE date=?',(day.isoformat(),))
        else:
            validate_max_stops(limit)
            db.execute('INSERT INTO route_day_limits(date,max_stops) VALUES(?,?) '
                       'ON CONFLICT(date) DO UPDATE SET max_stops=excluded.max_stops',(day.isoformat(),limit))
        return {'ok':True,'day_limit':limit}
    if route == '/api/route/preferences':
        max_stops=validate_max_stops(payload.get('max_stops'))
        if route_preferences(db)['max_stops'] != max_stops:
            db.execute("INSERT INTO project_documents(key,content) VALUES('route_preferences',?) "
                       "ON CONFLICT(key) DO UPDATE SET content=excluded.content,revision=revision+1",
                       (json.dumps({'max_stops':max_stops}),))
        return {'ok':True,'max_stops':max_stops}
    if route == '/api/route/day-status':
        day=date.fromisoformat(payload['date'])
        if not date(2000,1,1)<=day<=date.today():
            raise ValueError('Marque somente dias que já chegaram, desde 2000.')
        flag=payload.get('flag'); enabled=payload.get('enabled')
        if flag not in ('rain_full','no_water') or not isinstance(enabled,bool):
            raise ValueError('Marcação do dia inválida.')
        if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
        key=day.isoformat(); status=day_status(db,key)
        if flag=='rain_full':
            if enabled:
                if status['rain_mm'] is not None:
                    raise ValueError('Este dia tem chuva medida em mm. Edite a chuva para mudar a forma de registro.')
                db.execute("INSERT INTO events(date,kind,basis) VALUES(?,'rain','rain_cycle_reference') "
                           "ON CONFLICT(date) WHERE kind='rain' DO UPDATE SET basis='rain_cycle_reference'",(key,))
            else:
                db.execute("DELETE FROM events WHERE date=? AND kind='rain' AND basis='rain_cycle_reference'",(key,))
        elif enabled:
            if status['has_watering']:
                raise ValueError('Há rega registrada neste dia. Desfaça o registro incorreto antes de marcar “Não reguei”.')
            db.execute('INSERT OR IGNORE INTO unwatered_days(date) VALUES(?)',(key,))
        else:
            db.execute('DELETE FROM unwatered_days WHERE date=?',(key,))
        return {'ok':True,'day_status':day_status(db,key)}
    if route == '/api/route/undo':
        cursor=db.execute('DELETE FROM sprinkler_done WHERE id=?',(payload['id'],))
        if not cursor.rowcount:raise ValueError('Registro não encontrado.')
        return {'ok':True}
    if route == '/api/route/targets':
        overrides=payload.get('targets')
        if not isinstance(overrides,dict) or len(overrides)>300:raise ValueError('Metas inválidas.')
        clean={}
        for key,t in overrides.items():
            if not isinstance(t,dict) or not isinstance(t.get('enabled'),bool):raise ValueError('Meta inválida.')
            clean[key]={'volume_l':number(t.get('volume_l'),1,5000,'Litros por ciclo'),
                        'area_m2':number(t.get('area_m2'),.1,500,'Área de rega'),
                        'interval_days':number(t.get('interval_days'),1,60,'Intervalo'),
                        'enabled':t['enabled']}
        db.execute("INSERT INTO project_documents(key,content) VALUES('route_targets',?) ON CONFLICT(key) DO UPDATE SET content=excluded.content, revision=revision+1",(json.dumps(clean),))
        return {'ok':True}
    if route == '/api/route/build':
        requested=date.fromisoformat(payload['date'])
        today=date.today()
        yesterday=(today-timedelta(days=1)).isoformat()
        mode=payload.get('mode','uniform')
        basis=basis_token(db)
        row=db.execute("SELECT content,revision FROM project_documents WHERE key='map'").fetchone()
        mapped=json.loads(row['content'])
        target_row=db.execute("SELECT content FROM project_documents WHERE key='route_targets'").fetchone()
        overrides=json.loads(target_row['content']) if target_row else {}
        plants=[dict(r) for r in db.execute('SELECT * FROM plants')]
        events=[dict(r) for r in db.execute('SELECT * FROM events ORDER BY date,id')]
        records=[json.loads(r['content'])|{'record_id':r['id']} for r in db.execute('SELECT * FROM sprinkler_done ORDER BY date,id')]
        skipped_dates=[r['date'] for r in db.execute('SELECT date FROM unwatered_days')]
        efficiency=db.execute('SELECT rain_efficiency FROM settings').fetchone()[0]
        preferences=route_preferences(db)
        policy=route_policy(db)
        complete_dose_from=policy.get('complete_dose_from')
        day_limits=dict(db.execute('SELECT date,max_stops FROM route_day_limits'))
        protected_stops=(stops_deferred_to_today(db,yesterday,today.isoformat(),mapped)
                         if mode=='nine' and requested>=today else ())
        plan=build_plan(mapped,plants,overrides,events,records,efficiency,requested,today=today,
                        skipped_dates=skipped_dates,mode=mode,max_stops=preferences['max_stops'],
                        complete_dose_from=date.fromisoformat(complete_dose_from) if complete_dose_from else None,
                        variable_stops_from=date.fromisoformat(policy['variable_stops_from']),day_limits=day_limits,
                        group_stops_from=date.fromisoformat(policy['group_stops_from']),
                        protected_stops=protected_stops)
        plan['preferences']=preferences
        plan['policy']=policy
        plan['day_status']=day_status(db,requested.isoformat())
        plan['recovery_stop_limit']=(recovery_stop_limit(plan,day_status(db,yesterday))
                                     if mode=='nine' and requested==today else None)
        plan['day_correction']=day_corrections.status(db,requested.isoformat(),mapped['irrigation'])
        names={p['id']:p['name'] for p in plants}
        plan['manual_watering']=[e|{'plant_name':names.get(e['plant_id'],'Planta')} for e in events if e['date']==requested.isoformat() and e['kind']=='water']
        plan['id']=uuid.uuid4().hex
        if basis!=basis_token(db):raise ValueError('Dados alterados durante o cálculo. Calcule novamente.')
        plan['basis_token']=basis
        plan['map_revision']=row['revision']
        plan['completion_revision']=max((r['record_id'] for r in records),default=0)
        db.execute('INSERT INTO sprinkler_runs(id,date,content) VALUES(?,?,?)',(plan['id'],plan['date'],json.dumps(plan,ensure_ascii=False)))
        return plan
    if route == '/api/route/confirm':
        if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT content FROM sprinkler_runs WHERE id=?',(payload['run_id'],)).fetchone()
        if not row:raise ValueError('Roteiro não encontrado. Gere novamente.')
        plan=json.loads(row['content'])
        if date.fromisoformat(plan['date'])>date.today():raise ValueError('Não é possível confirmar uma rega futura.')
        if plan.get('historical'):raise ValueError('Esta consulta do passado é uma simulação, não uma rega realizada.')
        if db.execute('SELECT 1 FROM unwatered_days WHERE date=?',(plan['date'],)).fetchone():
            raise ValueError('Desmarque “Não reguei” neste dia antes de confirmar uma parada.')
        if db.execute('SELECT 1 FROM sprinkler_done WHERE run_id=? AND point_id=?',(plan['id'],payload['point_id'])).fetchone():
            return {'ok':True,'already_done':True}
        expected=LIMITED_VERSION if plan.get('mode')=='nine' else ALGORITHM_VERSION
        if plan.get('algorithm')!=expected:raise ValueError('Este roteiro usa um cálculo antigo. Recalcule antes de confirmar.')
        override=db.execute('SELECT max_stops FROM route_day_limits WHERE date=?',(plan['date'],)).fetchone()
        max_stops=override[0] if override else route_preferences(db)['max_stops']
        if plan.get('mode')=='nine' and db.execute('SELECT COUNT(*) FROM sprinkler_done WHERE date=?',(plan['date'],)).fetchone()[0]>=max_stops:
            raise ValueError(f'O limite de {max_stops} paradas deste dia já foi atingido. A pendência segue para os próximos dias.')
        if plan.get('basis_token')!=basis_token(db):raise ValueError('As regas, metas ou configurações mudaram. Recalcule o roteiro.')
        latest=db.execute('SELECT COALESCE(MAX(id),0) FROM sprinkler_done').fetchone()[0]
        revision=db.execute("SELECT revision FROM project_documents WHERE key='map'").fetchone()[0]
        if latest!=plan['completion_revision'] or revision!=plan['map_revision']:
            raise ValueError('O mapa ou as regas mudaram. Gere novamente o roteiro antes de confirmar.')
        point=next((p for p in plan['points'] if p['id']==payload['point_id']),None)
        if not point:raise ValueError('Ponto não encontrado.')
        minutes=number(payload['minutes'],.1,720,'Minutos realizados')
        entry={'date':plan['date'],'point':{**point,'minutes':minutes},'config':plan['config'],
               'flow':plan['flow'],'flow_estimated':plan['flow_estimated'],
               'due_ids':[r['id'] for r in plan['reports'] if r['due']], 'mode':plan.get('mode','uniform')}
        db.execute('INSERT INTO sprinkler_done(run_id,point_id,date,content) VALUES(?,?,?,?)',
                   (plan['id'],point['id'],plan['date'],json.dumps(entry)))
        return {'ok':True}
    raise ValueError('Rota de roteiro desconhecida.')
