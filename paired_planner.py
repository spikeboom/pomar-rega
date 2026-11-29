"""Agrupa visitas à mesma posição em dois dias, conferindo cada árvore nos dois roteiros."""
from dataclasses import dataclass


@dataclass
class DayResult:
    due: set
    evaluation: tuple
    credited: dict
    completed: set


def evaluate_day(soil, points, *, check_practical):
    due = soil.due_ids()
    evaluation = soil.evaluate_points(points)
    checked, depths, trimmed, allocation = evaluation
    if trimmed:
        return None
    if check_practical and checked:
        practical = next(soil.practical_routes(checked, sorted(due)), None)
        if practical is None or len(practical[1]) != len(checked):
            return None
    credited = {tid: min(soil.balance[tid], water) for tid, water in allocation.items()}
    soil.credit_depths(depths)
    return DayResult(due, evaluation, credited, due - soil.pending)


def evaluate_pair(validator, routes, *, check_practical):
    soil = validator.forecast_copy()
    first = evaluate_day(soil, routes[0], check_practical=check_practical)
    if first is None:
        return None
    soil.advance()
    second = evaluate_day(soil, routes[1], check_practical=check_practical)
    if second is None:
        return None
    return first, second, soil


def preserves_doses(baseline, trial):
    first, second, soil = trial
    old_first, old_second, old_soil = baseline
    # A visita combinada também deve deixar a mesma capacidade disponível para o
    # roteiro seguinte, após a drenagem diária nas áreas das raízes.
    if any(s > max(previous, drain) + 1e-7
           for s, previous, drain in zip(soil.stored, old_soil.stored, soil.drain)):
        return False
    if not old_first.completed <= first.completed:
        return False
    for tid in old_first.credited:
        old_cycles = int(tid in old_first.completed) + int(tid in old_second.completed)
        cycles = int(tid in first.completed) + int(tid in second.completed)
        if cycles < old_cycles:
            return False
        if first.credited[tid] + second.credited[tid] + 1e-7 < old_first.credited[tid] + old_second.credited[tid]:
            return False
    return True


def forecast_after(models, points):
    projected = [m.forecast_copy() for m in models]
    for m in projected:
        m.water(points, m.config, m.flow)
        m.advance()
    return projected


def fit_reference(model, validator, reference, plan):
    """Mantém as posições de referência enquanto forem viáveis no solo real."""
    trial = evaluate_day(validator.forecast_copy(), plan['points'], check_practical=True)
    if trial is None:
        return None
    original = evaluate_day(reference.forecast_copy(), plan['points'], check_practical=False)
    if (not original.completed <= trial.completed or
            any(trial.credited[t] + 1e-7 < v for t, v in original.credited.items())):
        return None
    return model.describe_route(validator, [], plan['max_stops'], True, trial.due, trial.evaluation)


def group_repeated_stops(model, validator, completed, today, tomorrow, date, next_date,
                         protected_stops=()):
    routes = (today['points'], tomorrow['points'])
    common = {p['id'] for p in routes[0]} & {p['id'] for p in routes[1]}
    if not common:
        return today, None

    baseline = evaluate_pair(validator, routes, check_practical=True)
    if baseline is None:
        return today, None
    changes = []
    dates = (date, next_date)
    accepted = baseline
    for point_id in sorted(common):
        # Antecipar mantém o crédito mais cedo. Adiar pode abrir espaço no solo.
        for destination in (0, 1):
            if destination == 1 and point_id in protected_stops:
                continue
            source = 1 - destination
            removed = next(p for p in routes[source] if p['id'] == point_id)
            candidate = list(routes)
            candidate[source] = [p for p in routes[source] if p['id'] != point_id]
            candidate[destination] = [
                p | {'minutes': p['minutes'] + removed['minutes']} if p['id'] == point_id else p
                for p in routes[destination]]
            minutes = [p['minutes'] for p in candidate[destination]]
            already_watered = sum(r['point']['minutes'] for r in completed) if destination == 0 else 0
            if max(minutes) > 90 or already_watered + sum(minutes) > 720:
                continue
            trial = evaluate_pair(validator, candidate, check_practical=True)
            if trial is not None and preserves_doses(baseline, trial):
                routes = candidate
                accepted = trial
                changes.append({'id': point_id, 'from': dates[source], 'to': dates[destination]})
                break
    if not changes:
        return today, None

    # describe_route usa os saldos do início do dia para os relatórios.
    next_soil = validator.forecast_copy()
    next_soil.credit_depths(accepted[0].evaluation[1])
    next_soil.advance()
    plans = []
    for soil, records, limit, result in (
            (validator, completed, today['max_stops'], accepted[0]),
            (next_soil, [], tomorrow['max_stops'], accepted[1])):
        plan = model.describe_route(soil, records, limit, True, result.due, result.evaluation)
        plan['grouped_stops'] = changes
        plans.append(plan)
    return tuple(plans)

def remaining_grouped_plan(model, validator, plan, completed):
    """Conserva a segunda visita ao confirmar as paradas com os tempos previstos."""
    if not completed:
        return plan
    remaining = {p['id']: p for p in plan['points']}
    for record in completed:
        point = record['point']
        expected = remaining.pop(point['id'], None)
        if (expected is None or any(expected[k] != point[k] for k in ('x', 'y', 'minutes'))
                or record['flow'] != model.flow or record['config'] != model.config):
            return None
    evaluation = validator.evaluate_points(list(remaining.values()))
    if evaluation[2]:
        return None
    result = model.describe_route(validator, completed, plan['max_stops'], True,
                                  validator.due_ids(), evaluation)
    result['grouped_stops'] = plan['grouped_stops']
    return result
