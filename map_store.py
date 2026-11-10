"""Validação do mapa e plano de aspersão persistidos com o calendário."""
import json
import math
import re


def numeric(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'Medida inválida no mapa: esperado número entre {low} e {high}.')


def validate_map(data):
    if not isinstance(data, dict) or data.get('version') != 1:
        raise ValueError('Formato do mapa inválido.')
    numeric(data.get('width'), 1, 100)
    numeric(data.get('height'), 1, 100)
    items = data.get('items')
    if not isinstance(items, list) or len(items) > 300:
        raise ValueError('O mapa aceita até 300 elementos.')
    ids = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('Elemento inválido.')
        key = item.get('id')
        if not isinstance(key, str) or len(key) > 100 or key in ids:
            raise ValueError('Identificador inválido ou repetido.')
        ids.add(key)
        if item.get('type') not in ('circle', 'rect', 'sprinkler'):
            raise ValueError('Tipo de elemento inválido.')
        for key in ('name', 'species', 'size', 'category', 'condition'):
            value = item.get(key, '')
            if not isinstance(value, str) or len(value) > 100:
                raise ValueError('Classificação inválida.')
        for key in ('x', 'y'):
            numeric(item.get(key), 0, data['width' if key == 'x' else 'height'])
        for key in ('w', 'h'):
            numeric(item.get(key), .05, 100)
        numeric(item.get('rotation'), -36000, 36000)
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', str(item.get('color', ''))):
            raise ValueError('Cor inválida.')
        if 'locked' in item and not isinstance(item['locked'], bool):
            raise ValueError('Cadeado inválido.')
        if 'treeNo' in item:
            numeric(item['treeNo'], 1, 9999)
        if item['type'] == 'sprinkler':
            numeric(item.get('minutes'), 0, 1440)
            if not isinstance(item.get('enabled'), bool):
                raise ValueError('Estado do aspersor inválido.')
    sim = data.get('irrigation')
    if sim is not None:
        if not isinstance(sim, dict):
            raise ValueError('Plano de rega inválido.')
        numeric(sim.get('radius'), .1, 20)
        if sim.get('flow') is not None:
            numeric(sim['flow'], .01, 200)
        if not isinstance(sim.get('showHeat'), bool):
            raise ValueError('Opção de simulação inválida.')
        sim['distribution']='uniform'
        for key in ('bands','contrast','margin','tau','redistribute'):
            sim.pop(key,None)
    # Retorna uma cópia serializável, sem permitir NaN ou referências mutáveis.
    return json.loads(json.dumps(data, allow_nan=False))
