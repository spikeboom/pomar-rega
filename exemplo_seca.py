"""Gera os cenários do portfólio sem abrir o banco ou o mapa do quintal."""
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3

from limited_planner import build_limited
from planner import targets_for


# Coordenadas em metros, com origem no canto superior esquerdo do mapa fictício.
TREES = [
    ('Bananeira', 1.1, 1.7), ('Bananeira', 2.7, 1.15), ('Bananeira', 2.2, 3.25),
    ('Goiabeira', 5.1, 1.55), ('Limoeiro', 8.1, 1.7), ('Abacateiro', 6.55, 4.65),
    ('Acerola', 1.55, 5.8), ('Pitanga', 3.95, 5.7),
]
WIDTH, HEIGHT = 9.5, 7.5
FLOW, LIMIT = 10, 4
RADII = (1, 1.43, 2)


def initial_profiles():
    db = sqlite3.connect(':memory:')
    try:
        db.row_factory = sqlite3.Row
        db.executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
        return [dict(row) for row in db.execute('SELECT * FROM plants ORDER BY id')]
    finally:
        db.close()


def example():
    profiles = initial_profiles()
    items = [
        dict(id=str(i), treeNo=i, type='circle', species=name, name=name, x=x, y=y, w=1)
        for i, (name, x, y) in enumerate(TREES, 1)
    ]
    yard = dict(items=items, width=WIDTH, height=HEIGHT)
    targets = targets_for(yard, profiles, {})
    trees = [
        dict(species=t['species'], x=t['x'], y=t['y'], interval=t['interval_days'], dose=t['volume_l'])
        for t in targets
    ]
    # Uma chuva completa reinicia todos os ciclos. Quatro dias depois começa a rega.
    rain = date(2026, 11, 1)
    events = [dict(date=rain.isoformat(), kind='rain', basis='rain_cycle_reference')]
    start = rain + timedelta(days=4)
    plans = []
    for radius in RADII:
        yard['irrigation'] = dict(distribution='uniform', radius=radius, flow=FLOW)
        for day in range(4, 7):
            plan = build_limited(
                yard, profiles, {}, events, [], .8, rain + timedelta(days=day), start, (),
                max_stops=LIMIT, variable_stops_from=start,
            )
            # A ordem dos saldos segue a das árvores em todos os cenários.
            balances = [dict(due=r['due'], need=r['required_l'], credit=r['credited_l'])
                        for r in plan['reports']]
            stops = [dict(x=p['x'], y=p['y'], minutes=p['minutes']) for p in plan['points']]
            plans.append(dict(day=day, radius=radius, stops=stops, balances=balances))
    return dict(width=WIDTH, height=HEIGHT, flow=FLOW, limit=LIMIT, trees=trees, plans=plans)


if __name__ == '__main__':
    print(json.dumps(example(), ensure_ascii=False, indent=2))
