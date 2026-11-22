#!/usr/bin/env python3
"""Servidor local, sem pacotes de terceiros. Execute: python3 server.py"""
import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import sqlite3
from datetime import date
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from engine import calculate, hose_flow, DEFAULT_FLOW_LPM
from map_store import validate_map
import planner_api

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get('POMAR_DB', ROOT / 'data' / 'pomar.sqlite3'))


@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        columns = [r['name'] for r in db.execute('PRAGMA table_info(events)')]
        if columns and 'basis' not in columns:
            db.executescript((ROOT / 'migrate_v2.sql').read_text())
        existing = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
        if existing and 'rain_observation' not in existing['sql']:
            db.executescript((ROOT / 'migrate_v3.sql').read_text())
        existing = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
        if existing and 'rain_cycle_reference' not in existing['sql']:
            db.executescript((ROOT / 'migrate_v4.sql').read_text())
        db.executescript((ROOT / 'schema.sql').read_text())
        seed = validate_map(json.loads((ROOT / 'data' / 'mapa-inicial.json').read_text()))
        db.execute('INSERT OR IGNORE INTO project_documents(key, content) VALUES(?,?)', ('map', json.dumps(seed, ensure_ascii=False)))
        today = date.today().isoformat()
        db.execute('INSERT OR IGNORE INTO project_documents(key, content) VALUES(?,?)',
                   ('route_policy',json.dumps({'assume_completed_from':today,'complete_dose_from':today})))
        policy = planner_api.route_policy(db)
        if any(key not in policy for key in ('complete_dose_from', 'variable_stops_from', 'group_stops_from')):
            policy.setdefault('complete_dose_from', today)
            policy.setdefault('variable_stops_from', today)
            policy.setdefault('group_stops_from', today)
            db.execute("UPDATE project_documents SET content=?,revision=revision+1 WHERE key='route_policy'",
                       (json.dumps(policy),))
        existing_map=db.execute("SELECT content FROM project_documents WHERE key='map'").fetchone()
        previous=json.loads(existing_map['content'])
        normalized=validate_map(json.loads(existing_map['content']))
        if previous!=normalized:
            db.execute("UPDATE project_documents SET content=?,revision=revision+1 WHERE key='map'",(json.dumps(normalized,ensure_ascii=False),))


def number(value, low, high, label):
    if isinstance(value, bool):
        raise ValueError(f'{label}: informe um número válido.')
    try:
        value = float(value)
    except (ValueError, TypeError):
        raise ValueError(f'{label}: informe um número válido.')
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}: use um valor entre {low} e {high}.')
    return value


def valid_date(value, past=False):
    parsed = date.fromisoformat(value)
    if parsed < date(2000, 1, 1) or parsed > date(2100, 12, 31):
        raise ValueError('Use uma data entre 2000 e 2100.')
    if past and parsed > date.today():
        raise ValueError('Registre somente chuva ou rega que já aconteceu. Datas futuras são projeções.')
    return parsed


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'static'), **kwargs)

    def end_headers(self):
        # Revalida os arquivos locais após atualizações, inclusive respostas 304.
        # As rotas da API mantêm sua política própria (no-store).
        if not urlparse(self.path).path.startswith('/api/'):
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def send_json(self, data, status=200):
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urlparse(self.path)
        if path.path == '/api/state':
            try:
                query = parse_qs(path.query)
                start = valid_date(query.get('start', [date.today().isoformat()])[0])
                days = int(number(query.get('days', [28])[0], 1, 366, 'Dias'))
                with connect() as db:
                    plants = [dict(r) for r in db.execute('SELECT * FROM plants ORDER BY id')]
                    events = [dict(r) for r in db.execute('SELECT * FROM events ORDER BY date, id')]
                    settings = dict(db.execute('SELECT * FROM settings').fetchone())
                    sprinkler_records=[json.loads(r['content'])|{'record_id':r['id']} for r in db.execute('SELECT * FROM sprinkler_done ORDER BY date DESC,id DESC')]
                    skipped_dates=[r['date'] for r in db.execute('SELECT date FROM unwatered_days ORDER BY date')]
                settings['effective_flow_lpm'] = hose_flow(settings)
                settings['default_flow_lpm'] = DEFAULT_FLOW_LPM
                settings['flow_estimated'] = settings['flow_lpm'] is None
                forecast = calculate(plants, events, settings, start, days, skipped_dates=skipped_dates)
                current = calculate(plants, events, settings, date.today(), 90, skipped_dates=skipped_dates)
                self.send_json({'plants': plants, 'events': events, 'settings': settings,
                                'today': date.today().isoformat(), 'calendar': forecast['days'],
                                'current': current['days'][0], 'upcoming': current['days'][1:15],
                                'next_due': current['next_due'], 'sprinkler_records':sprinkler_records,
                                'unwatered_days':skipped_dates})
            except (ValueError, TypeError, OverflowError) as e:
                self.send_json({'error': str(e)}, 400)
        elif path.path == '/api/map':
            with connect() as db:
                row = db.execute("SELECT content, revision FROM project_documents WHERE key='map'").fetchone()
            self.send_json({'map': json.loads(row['content']), 'revision': row['revision']})
        elif path.path == '/api/backup':
            with connect() as db:
                data = '\n'.join(db.iterdump()).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/sql; charset=utf-8')
            self.send_header('Content-Disposition', 'attachment; filename="pomar-backup.sql"')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path.path.startswith('/api/'):
            self.send_json({'error': 'Rota não encontrada.'}, 404)
        else:
            super().do_GET()

    def do_POST(self):
        # Rejeita formulários e requisições vindos de outros sites.
        origin = self.headers.get('Origin')
        local_address, port = self.connection.getsockname()
        allowed = {f'http://{host}:{port}' for host in (local_address, '127.0.0.1', 'localhost')}
        if alias := getattr(self.server, 'host_alias', None):
            allowed.add(f'http://{alias}:{port}')
        if origin and origin not in allowed:
            self.send_json({'error': 'Origem não permitida.'}, 403)
            return
        try:
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('Envie JSON.')
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= 300000:
                raise ValueError('Tamanho de requisição inválido.')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('Envie um objeto JSON.')
            route = urlparse(self.path).path
            with connect() as db:
                if route.startswith('/api/route/'):
                    result=planner_api.post(route,payload,db,number)
                    db.commit()
                    self.send_json(result)
                    return
                elif route == '/api/map':
                    value = validate_map(payload['map'])
                    revision = payload.get('revision')
                    if isinstance(revision, bool) or not isinstance(revision, int):
                        raise ValueError('Revisão do mapa inválida.')
                    cursor = db.execute("UPDATE project_documents SET content=?, revision=revision+1 WHERE key='map' AND revision=?", (json.dumps(value, ensure_ascii=False, allow_nan=False), revision))
                    if not cursor.rowcount:
                        self.send_json({'error': 'O mapa mudou em outra aba. Exporte suas edições e recarregue antes de continuar.'}, 409)
                        return
                    self.send_json({'ok': True, 'revision': revision + 1})
                    return
                elif route == '/api/events':
                    db.execute('BEGIN IMMEDIATE')
                    day = valid_date(payload['date'], past=True).isoformat()
                    kind = payload['kind']
                    if kind not in ('rain', 'water'):
                        raise ValueError('Tipo de registro inválido.')
                    basis = payload.get('basis', 'quantity')
                    if basis not in ('quantity', 'cycle_reference', 'rain_observation', 'rain_cycle_reference') or (kind == 'rain' and basis == 'cycle_reference') or (kind == 'water' and basis in ('rain_observation', 'rain_cycle_reference')):
                        raise ValueError('Tipo de quantidade inválido.')
                    if kind == 'water' and db.execute('SELECT 1 FROM unwatered_days WHERE date=?',(day,)).fetchone():
                        raise ValueError('Desmarque “Não reguei” neste dia antes de registrar uma rega.')
                    amount = number(payload['amount'], 0.01, 500 if kind == 'rain' else 10000, 'Quantidade') if basis == 'quantity' else None
                    time_min = time_max = None
                    if basis == 'cycle_reference' and payload.get('time_min') is not None:
                        time_min = number(payload['time_min'], 0.01, 1440, 'Tempo mínimo')
                        time_max = number(payload['time_max'], time_min, 1440, 'Tempo máximo')
                    pid = payload.get('plant_id') if kind == 'water' else None
                    if kind == 'water' and not db.execute('SELECT 1 FROM plants WHERE id=?', (pid,)).fetchone():
                        raise ValueError('Árvore não encontrada.')
                    flow = db.execute('SELECT flow_lpm FROM settings').fetchone()[0]
                    notes = str(payload.get('notes', ''))[:1000]
                    if kind == 'rain':
                        # Total diário: substituir evita dobrar a chuva num segundo envio.
                        db.execute('DELETE FROM events WHERE kind=? AND date=?', ('rain', day))
                    db.execute('INSERT INTO events(date,kind,plant_id,amount,basis,time_min,time_max,flow_lpm,notes) VALUES(?,?,?,?,?,?,?,?,?)',
                               (day, kind, pid, amount, basis, time_min, time_max,
                                flow if kind == 'water' and basis == 'quantity' else None, notes))
                elif route == '/api/events/delete':
                    cursor = db.execute('DELETE FROM events WHERE id=?', (payload['id'],))
                    if not cursor.rowcount:
                        raise ValueError('Registro não encontrado.')
                elif route == '/api/settings':
                    flow = payload.get('flow_lpm')
                    flow = number(flow, 0.01, 200, 'Vazão') if flow is not None else None
                    efficiency = number(payload['rain_efficiency'], 0, 1, 'Aproveitamento da chuva')
                    db.execute('UPDATE settings SET flow_lpm=?, rain_efficiency=? WHERE id=1', (flow, efficiency))
                elif route == '/api/plants':
                    p = payload
                    volume = number(p['volume_l'], 1, 5000, 'Volume')
                    interval = number(p['interval_days'], 1, 60, 'Intervalo')
                    area = number(p['area_m2'], 0.1, 500, 'Área')
                    cursor = db.execute('UPDATE plants SET volume_l=?,interval_days=?,area_m2=?,notes=? WHERE id=?',
                                       (volume, interval, area, str(p.get('notes', ''))[:1000], p['id']))
                    if not cursor.rowcount:
                        raise ValueError('Árvore não encontrada.')
                elif route == '/api/calibrated':
                    db.execute('UPDATE settings SET calibrated=1 WHERE id=1')
                else:
                    self.send_json({'error': 'Rota não encontrada.'}, 404)
                    return
            self.send_json({'ok': True})
        except (ValueError, KeyError, TypeError, sqlite3.IntegrityError) as e:
            self.send_json({'error': str(e)}, 400)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Pomar • calendário de rega local')
    parser.add_argument('--host', default='127.0.0.1', help='Endereço IPv4 em que o Pomar deve escutar')
    parser.add_argument('--host-alias', help='Nome local adicional permitido para acessar o Pomar')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    initialize()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.host_alias = args.host_alias
    address = args.host_alias or ('127.0.0.1' if args.host == '0.0.0.0' else server.server_address[0])
    print(f'Pomar disponível em http://{address}:{server.server_port}', flush=True)
    print('Para encerrar: Ctrl+C. Seus registros ficam salvos no SQLite.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
