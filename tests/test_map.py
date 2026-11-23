import copy
from contextlib import closing
from datetime import date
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
import server
from map_store import validate_map


class MapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_db = server.DB
        server.DB = Path(self.temp.name) / 'map.sqlite3'
        server.initialize()
        self.http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.http.server_port}'

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join()
        server.DB = self.original_db
        self.temp.cleanup()

    def request(self, route, data=None):
        request = Request(self.url + route, data=json.dumps(data).encode() if data else None,
                          headers={'Content-Type': 'application/json'})
        try:
            with urlopen(request) as response:
                return response.status, response.read()
        except HTTPError as error:
            with error:
                return error.code, error.read()

    def test_classifications_persist_with_calendar_backup_and_revision_conflicts(self):
        status, body = self.request('/api/map')
        self.assertEqual(status, 200)
        data = json.loads(body)
        trees = [i for i in data['map']['items'] if i['type'] == 'circle']
        self.assertEqual(len(trees), 21)
        self.assertTrue(all(i['species'] == 'Bananeira' for i in trees[:13]))
        self.assertEqual(trees[14]['species'], 'Abacateiro')
        self.assertEqual(trees[15]['species'], 'Pitanga')
        self.assertEqual(trees[17]['species'], 'Acerola')
        self.assertEqual(trees[20]['species'], 'Abacateiro')
        self.assertEqual(trees[20]['name'], '21 · Abacateiro alto')
        self.assertEqual(trees[20]['size'], 'Alto')
        trees[0]['condition'] = 'toco'
        trees[0]['locked'] = True
        self.assertEqual(self.request('/api/map', data)[0], 200)
        self.assertEqual(self.request('/api/map', data)[0], 409)
        server.initialize()
        saved = json.loads(self.request('/api/map')[1])
        self.assertEqual(saved['map']['items'][0]['condition'], 'toco')
        self.assertTrue(saved['map']['items'][0]['locked'])
        self.assertEqual(saved['revision'], 1)
        self.assertEqual(json.loads(self.request('/api/state')[1])['events'], [])
        dump = self.request('/api/backup')[1].decode()
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(dump)
            restored = json.loads(db.execute("SELECT content FROM project_documents WHERE key='map'").fetchone()[0])
            self.assertEqual(restored['items'][0]['condition'], 'toco')

    def test_invalid_simulation_rejected_without_overwriting(self):
        original = json.loads(self.request('/api/map')[1])
        for change in ('nan', 'invalid_option', 'negative', 'unknown_type'):
            data = copy.deepcopy(original)
            if change == 'nan':
                data['map']['irrigation']['flow'] = float('nan')
            elif change == 'invalid_option':
                data['map']['irrigation']['showHeat'] = 'invalid'
            elif change == 'negative':
                data['map']['items'][-1]['minutes'] = -1
            else:
                data['map']['items'][0]['type'] = 'unknown'
            self.assertEqual(self.request('/api/map', data)[0], 400)
        self.assertEqual(json.loads(self.request('/api/map')[1]), original)

    def test_route_radius_saves_in_shared_map_and_survives_restart(self):
        original = json.loads(self.request('/api/map')[1])
        original['map']['items'][0]['condition'] = 'toco'
        original['map']['irrigation']['flow'] = 600 / 53
        self.assertEqual(self.request('/api/map', original)[0], 200)
        before = json.loads(self.request('/api/map')[1])
        status, body = self.request('/api/route/sprinkler', {'radius_cm': 187.5})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result['radius'], 1.875)
        self.assertEqual(result['previous_revision'], before['revision'])
        server.initialize()
        saved = json.loads(self.request('/api/map')[1])
        expected = copy.deepcopy(before)
        expected['map']['irrigation']['radius'] = 1.875
        expected['revision'] += 1
        self.assertEqual(saved, expected)
        self.assertEqual(self.request('/api/map', before)[0], 409)
        # Repetir o valor não invalida mapas/roteiros sem necessidade.
        self.assertEqual(self.request('/api/route/sprinkler', {'radius_cm': 187.5})[0], 200)
        self.assertEqual(json.loads(self.request('/api/map')[1]), saved)
        for invalid in (None, True, 0, 9.9, 2000.1, 'abc', float('nan'), float('inf')):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.request('/api/route/sprinkler', {'radius_cm': invalid})[0], 400)
                self.assertEqual(json.loads(self.request('/api/map')[1]), saved)
        for boundary in (10, 2000):
            self.assertEqual(self.request('/api/route/sprinkler', {'radius_cm': boundary})[0], 200)
            self.assertEqual(json.loads(self.request('/api/map')[1])['map']['irrigation']['radius'], boundary / 100)

    def test_route_flow_persists_without_changing_radius_or_manual_calibration(self):
        before = json.loads(self.request('/api/map')[1])
        manual_settings = json.loads(self.request('/api/state')[1])['settings']
        status, body = self.request('/api/route/sprinkler', {'flow_lpm': 7.5})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['flow'], 7.5)
        self.assertEqual(json.loads(body)['radius'], before['map']['irrigation']['radius'])
        server.initialize()
        expected = copy.deepcopy(before)
        expected['map']['irrigation']['flow'] = 7.5
        expected['revision'] += 1
        self.assertEqual(json.loads(self.request('/api/map')[1]), expected)
        self.assertEqual(json.loads(self.request('/api/state')[1])['settings'], manual_settings)
        self.assertEqual(self.request('/api/route/sprinkler', {'flow_lpm': 7.5})[0], 200)
        self.assertEqual(json.loads(self.request('/api/map')[1]), expected)
        self.assertEqual(self.request('/api/map', before)[0], 409)
        for invalid in (None, True, 0, .001, 201, 'abc', float('nan'), float('inf')):
            with self.subTest(invalid=invalid):
                # Uma vazão inválida também impede salvar o raio enviado junto.
                self.assertEqual(self.request('/api/route/sprinkler', {'flow_lpm': invalid, 'radius_cm': 200})[0], 400)
                self.assertEqual(json.loads(self.request('/api/map')[1]), expected)
        self.assertEqual(self.request('/api/route/sprinkler', {'unknown': 1})[0], 400)
        for boundary in (.01, 200):
            self.assertEqual(self.request('/api/route/sprinkler', {'flow_lpm': boundary})[0], 200)
            self.assertEqual(json.loads(self.request('/api/map')[1])['map']['irrigation']['flow'], boundary)

    def test_new_settings_invalidate_plans_and_preserve_confirmed_profile(self):
        def post(route, payload):
            status, body = self.request('/api/route/' + route, payload)
            self.assertEqual(status, 200, body)
            return json.loads(body)
        payload = {'date': str(date.today()), 'mode': 'nine'}
        plan = post('build', payload)
        point = plan['points'][0]
        post('confirm', {'run_id': plan['id'], 'point_id': point['id'], 'minutes': .5})
        with server.connect() as db:
            original_record = db.execute('SELECT content FROM sprinkler_done').fetchone()[0]
        remaining = post('build', payload)
        post('sprinkler', {'radius_cm': 200})
        self.assertEqual(self.request('/api/route/confirm', {
            'run_id': remaining['id'], 'point_id': remaining['points'][0]['id'], 'minutes': 1})[0], 400)
        for mode in ('nine', 'uniform'):
            updated = post('build', payload | {'mode': mode})
            self.assertEqual(updated['config']['radius'], 2)
            self.assertEqual(updated['flow'], plan['flow'])
        post('sprinkler', {'flow_lpm': 7.5})
        self.assertEqual(self.request('/api/route/confirm', {
            'run_id': updated['id'], 'point_id': updated['points'][0]['id'], 'minutes': 1})[0], 400)
        revised = post('build', payload)
        self.assertEqual(revised['flow'], 7.5)
        self.assertEqual(revised['config']['flow'], 7.5)
        self.assertEqual(revised['config']['radius'], 2)
        self.assertEqual(revised['liters'], round(revised['minutes'] * 7.5, 1))
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT content FROM sprinkler_done').fetchone()[0], original_record)
        self.assertEqual(json.loads(original_record)['config']['radius'], plan['config']['radius'])
        self.assertEqual(json.loads(original_record)['flow'], plan['flow'])


if __name__ == '__main__':
    unittest.main()
