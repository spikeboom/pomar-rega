"""Correção explícita dos perfis já confirmados de um dia, com desfazer persistente."""
import json


def corrected(content, config):
    record=json.loads(content)
    record['config']['radius']=config['radius']
    record['config']['flow']=config.get('flow')
    record['flow']=config.get('flow') or 10.
    record['flow_estimated']=not bool(config.get('flow'))
    return record


def changes_for(rows, config):
    changes=[]
    for row in rows:
        after=corrected(row['content'],config)
        if after!=json.loads(row['content']):
            changes.append({'id':row['id'],'before':row['content'],
                            'after':json.dumps(after,ensure_ascii=False,allow_nan=False)})
    return changes


def latest(db, day):
    return db.execute('SELECT * FROM sprinkler_corrections WHERE date=? AND undone_at IS NULL ORDER BY id DESC LIMIT 1',
                      (day,)).fetchone()


def status(db, day, config):
    rows=db.execute('SELECT id,content FROM sprinkler_done WHERE date=? ORDER BY id',(day,)).fetchall()
    records=[json.loads(row['content']) for row in rows]
    undo=latest(db,day)
    return {'record_count':len(rows),'different_count':len(changes_for(rows,config)),
            'radius':config['radius'],'flow':config.get('flow') or 10.,
            'flow_estimated':not bool(config.get('flow')),
            'liters_before':round(sum(r['point']['minutes']*r['flow'] for r in records),1),
            'liters_after':round(sum(r['point']['minutes']*(config.get('flow') or 10.) for r in records),1),
            'undo_id':undo['id'] if undo else None}


def apply(db, day, config):
    rows=db.execute('SELECT id,content FROM sprinkler_done WHERE date=? ORDER BY id',(day,)).fetchall()
    if not rows:raise ValueError('Não há paradas confirmadas neste dia para corrigir.')
    changes=changes_for(rows,config)
    if not changes:return {'ok':True,'changed':0}
    batch={'radius':config['radius'],'flow':config.get('flow') or 10.,'changes':changes}
    cursor=db.execute('INSERT INTO sprinkler_corrections(date,content) VALUES(?,?)',
                      (day,json.dumps(batch,ensure_ascii=False,allow_nan=False)))
    for change in changes:
        db.execute('UPDATE sprinkler_done SET content=? WHERE id=?',(change['after'],change['id']))
    return {'ok':True,'changed':len(changes),'correction_id':cursor.lastrowid}


def undo(db, day, correction_id):
    batch=latest(db,day)
    if type(correction_id) is not int or not batch or batch['id']!=correction_id:
        raise ValueError('Desfaça a correção mais recente deste dia. Recalcule a tela.')
    changes=json.loads(batch['content'])['changes']
    restore=[]
    for change in changes:
        row=db.execute('SELECT date,content FROM sprinkler_done WHERE id=?',(change['id'],)).fetchone()
        if row is None:continue  # Não recria uma confirmação que o usuário desfez.
        if row['date']!=day or row['content']!=change['after']:
            raise ValueError('Um registro mudou após esta correção. Recalcule antes de desfazer.')
        restore.append(change)
    for change in restore:
        db.execute('UPDATE sprinkler_done SET content=? WHERE id=?',(change['before'],change['id']))
    db.execute('UPDATE sprinkler_corrections SET undone_at=CURRENT_TIMESTAMP WHERE id=?',(correction_id,))
    return {'ok':True,'restored':len(restore)}
