"""Balanço de água didático. Não estima evapotranspiração nem mede umidade real."""
from datetime import date, timedelta

DEFAULT_FLOW_LPM = 10.0  # Hipótese explícita para exibir minutos, não vazão medida.


def hose_flow(settings):
    return settings.get('flow_lpm') or DEFAULT_FLOW_LPM


def calculate(plants, events, settings, start, days=28, today=None, skipped_dates=()):
    today = today or date.today()
    flow = hose_flow(settings)
    end = start + timedelta(days=days - 1)
    first = min([today, start] + [date.fromisoformat(e['date']) for e in events])
    by_day = {}
    for event in events:
        by_day.setdefault(event['date'], []).append(event)
    deficit = {p['id']: p['volume_l'] for p in plants}
    uncertain = {p['id']: False for p in plants}
    skipped_dates = set(skipped_dates)
    result, next_due = [], {}
    current = first
    while current <= end:
        key = current.isoformat()
        actual = by_day.get(key, [])
        rain = sum(e['amount'] for e in actual if e['kind'] == 'rain' and e.get('amount') is not None)
        rain_unknown = any(e.get('basis') == 'rain_observation' for e in actual)
        rain_full = any(e.get('basis') == 'rain_cycle_reference' for e in actual)
        no_water = key in skipped_dates
        row = {'date': key, 'rain_mm': rain, 'rain_unknown': rain_unknown, 'rain_full': rain_full,
               'no_water': no_water, 'items': [], 'events': actual}
        for p in plants:
            pid, volume = p['id'], p['volume_l']
            if rain_unknown:
                uncertain[pid] = True
            demand = volume / p['interval_days']
            # Limite impede acumular "dívida" de rega de dias perdidos.
            deficit[pid] = min(volume, deficit[pid] + (demand if current > first else 0))
            rain_l = rain * p['area_m2'] * settings['rain_efficiency']
            deficit[pid] = max(0, deficit[pid] - rain_l)
            if rain_full:
                deficit[pid] = 0
                uncertain[pid] = False
            plant_events = [e for e in actual if e['kind'] == 'water' and e['plant_id'] == pid]
            cycle_confirmed = any(e.get('basis') == 'cycle_reference' for e in plant_events)
            # Referência explícita de ciclo concluído: data confirmada, volume desconhecido.
            # É uma hipótese de reposição completa para calcular as próximas datas,
            # nunca uma medição de litros nem uma constatação de umidade real.
            if cycle_confirmed:
                deficit[pid] = 0
            watered = sum(e['amount'] for e in plant_events if e.get('amount') is not None)
            deficit[pid] = max(0, deficit[pid] - watered)
            if deficit[pid] == 0 and not rain_unknown:
                uncertain[pid] = False
            due = deficit[pid] >= volume - 0.000001
            item = {'plant_id': pid, 'name': p['name'], 'due': due,
                    'liters': round(deficit[pid], 2), 'watered_l': watered,
                    'cycle_confirmed': cycle_confirmed,
                    'rain_uncertain': uncertain[pid],
                    'rain_credit_l': round(min(volume, rain_l), 2),
                    'minutes': round(deficit[pid] / flow, 1),
                    'scheduled_minutes': round(deficit[pid] / flow, 1) if due and current >= today and not no_water else 0,
                    'cycle_minutes': round(volume / flow, 1),
                    'flow_estimated': not bool(settings.get('flow_lpm'))}
            if current >= today and due and not no_water:
                next_due.setdefault(pid, key)
                # Apenas simulação: a recomendação NÃO vira evento no banco.
                deficit[pid] = 0
                uncertain[pid] = False
            row['items'].append(item)
        if current >= start:
            result.append(row)
        current += timedelta(days=1)
    return {'days': result, 'next_due': next_due}
