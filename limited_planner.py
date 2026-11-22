"""Modo experimental: saldo por planta, área parcial e limite de paradas/dia.

As participações das raízes e a capacidade local são hipóteses de planejamento,
não estimativas medidas de absorção. Água compartilhada nunca recebe crédito duplo.
"""
from datetime import date, timedelta
import math
from copy import copy
from planner import Planner, targets_for, density, inside
from spatial_optimizer import verify_and_trim
from paired_planner import fit_reference, forecast_after, group_repeated_stops, remaining_grouped_plan

ALGORITHM_VERSION = 'plant-v6-paired-stops'
VARIABLE_STOPS_VERSION = 'plant-v5-variable-stops'
COMPLETE_DOSE_VERSION = 'plant-v4-complete-dose'
PREVIOUS_ALGORITHM_VERSION = 'plant-v3-assumed'
DEFAULT_MAX_STOPS = 9
MAX_STOP_LIMIT = 50
CONCENTRATION = 2.0
DOSE_TOLERANCE = .03
MIN_EDGE_DISTANCE = .5
MIN_STOP_DISTANCE = .7
MIN_STOP_MINUTES = 2.
MIN_USEFUL_SHARE = .25
RETAIN_USEFUL_SHARE = .95


def validate_max_stops(value):
    if type(value) is not int or not 1 <= value <= MAX_STOP_LIMIT:
        raise ValueError(f'Pontos por dia: informe um inteiro entre 1 e {MAX_STOP_LIMIT}.')
    return value


def dose_indicator(required, allocated):
    """Compara litros atribuídos, antes do teto do crédito, com a dose pendente.

    Usa a precisão de 0,1 L exibida no relatório. O indicador descreve o plano,
    não um diagnóstico de encharcamento ou de absorção real pela planta.
    """
    need, water = round(required, 1), round(allocated, 1)
    excess = round(max(0., water-need), 1)
    percent = round(100*water/need, 1) if need > 0 else None
    if excess > 0:
        status = 'excess'
    elif need == 0:
        status = 'no_need'
    elif water >= need:
        status = 'met'
    elif water >= .9*need:
        status = 'near'
    elif water >= .6*need:
        status = 'partial_high'
    elif water >= .3*need:
        status = 'partial_low'
    else:
        status = 'low'
    return {'dose_percent':percent, 'dose_status':status, 'excess_l':excess}


class PlantPlanner(Planner):
    def __init__(self, mapped, targets, resolution=.2, candidates=True):
        super().__init__(mapped, targets, resolution, candidates)
        self.enabled = [t for t in targets if t['enabled']]
        self.by_id = {t['id']:t for t in self.enabled}
        self.balance = {t['id']:t['volume_l'] for t in self.enabled}
        self.pending = set(self.balance)
        self.age = {tid:0 for tid in self.balance}
        self.prioritize_completion = True
        self.owners = [[] for _ in self.cells]
        self.capacity = [float('inf')]*len(self.cells)
        self.drain = [0.]*len(self.cells)
        for t in self.enabled:
            for k in self.indices[t['id']]:
                self.owners[k].append((t['id'],t['target_mm']))
                self.capacity[k] = max(0. if math.isinf(self.capacity[k]) else self.capacity[k],
                                       CONCENTRATION*t['target_mm'])
                self.drain[k] = max(self.drain[k],CONCENTRATION*t['target_mm']/t['interval_days'])
        # Uma única porção física de água é repartida entre as raízes sobrepostas.
        self.shares = [[(tid,w/sum(v for _,v in owners)) for tid,w in owners]
                       for owners in self.owners]
        self.stored = [0.]*len(self.cells)
        self.headroom = self.capacity.copy()
        self.tree_rates = []
        for rates in self.base_rates:
            credits = {}
            for k,rate in rates:
                for tid,share in self.shares[k]:
                    credits[tid] = credits.get(tid,0.) + rate*self.step**2*share
            self.tree_rates.append(credits)

    def refresh_headroom(self):
        self.headroom = [max(0.,cap-stored) for cap,stored in zip(self.capacity,self.stored)]

    def settle(self):
        for tid in self.pending.copy():
            if self.balance[tid] <= DOSE_TOLERANCE*self.by_id[tid]['volume_l']:
                self.pending.discard(tid)
                self.age[tid] = 0
                if self.prioritize_completion:
                    # Quita a tolerância do ciclo sem alterar a água armazenada no solo.
                    self.balance[tid] = 0.

    def advance(self):
        for t in self.enabled:
            tid = t['id']
            self.balance[tid] = min(t['volume_l'],self.balance[tid]+t['volume_l']/t['interval_days'])
        for tid in self.due_ids():
            self.age[tid] += 1
        self.stored = [max(0.,v-d) for v,d in zip(self.stored,self.drain)]
        self.refresh_headroom()

    def credit_depths(self, depths):
        credit = {tid:0. for tid in self.balance}
        for k,depth in enumerate(depths):
            retained = min(depth,self.headroom[k])
            self.stored[k] = min(self.capacity[k],self.stored[k]+depth)
            for tid,share in self.shares[k]:
                credit[tid] += retained*self.step**2*share
        for tid,value in credit.items():
            self.balance[tid] = max(0.,self.balance[tid]-value)
        self.refresh_headroom()
        self.settle()

    def water(self, points, config, flow):
        self.credit_depths([sum(flow*density(math.hypot(x-p['x'],y-p['y']),p['minutes'],config)
                               for p in points) for x,y in self.cells])

    def rain(self, mm):
        self.credit_depths([mm]*len(self.cells))

    def full_rain(self):
        self.balance = {tid:0. for tid in self.balance}
        self.pending.clear()
        self.age = {tid:0 for tid in self.age}
        self.stored = [depth for depth in self.cycle_depth]
        self.refresh_headroom()

    def legacy(self, event):
        number = {2:19,3:20,4:15}.get(event.get('plant_id'))
        for t in self.enabled:
            if number is None or t.get('treeNo') != number:
                continue
            tid=t['id']; indices=self.indices[tid]
            amount=self.balance[tid] if event.get('basis')=='cycle_reference' else event.get('amount',0.) or 0.
            self.balance[tid]=max(0.,self.balance[tid]-amount)
            depth=amount/max(self.step**2,len(indices)*self.step**2)
            for k in indices:self.stored[k]=min(self.capacity[k],self.stored[k]+depth)
        self.refresh_headroom()
        self.settle()

    def due_ids(self):
        fraction = 1. if self.prioritize_completion else .9
        tolerance = 1e-9 if self.prioritize_completion else 0.
        self.pending.update(t['id'] for t in self.enabled
                            if self.balance[t['id']] >= fraction*t['volume_l']-tolerance)
        return set(self.pending)

    def choose(self, limit, excluded, balance, age, due, prefer_completion, scores):
        if limit<=0 or not due:return [], True
        demand={tid:balance[tid] if tid in due else 0. for tid in balance}
        weight={tid:1.+.1*min(age[tid],20) for tid in demand}
        volume={tid:t['volume_l'] for tid,t in self.by_id.items()}
        times={}; applied=[0.]*len(self.cells); credits={tid:0. for tid in demand}
        # Cache de contribuição uniforme; todo tempo continua limitado pelo solo.
        def apply(j, minutes):
            for k,rate in self.base_rates[j]:applied[k]+=rate*minutes
            for tid,rate in self.tree_rates[j].items():credits[tid]+=rate*minutes
        def best_stop():
            best=None; best_gain=4.0
            total=sum(times.values())
            for j,c in enumerate(self.candidates):
                if j in times or (c['x'],c['y']) in excluded:continue
                upper=min(90.,720.-total, min((self.headroom[k]-applied[k])/rate for k,rate in self.base_rates[j] if rate>0))
                upper=math.floor((upper+1e-8)*2)/2
                if upper<.5:continue
                rates=self.tree_rates[j]
                deficits=tuple(max(0.,demand[tid]-credits[tid]) for tid in rates)
                if not any(deficits):
                    continue
                # O valor de uma posição depende só dos saldos atingidos e do tempo disponível.
                # A mesma situação aparece ao experimentar diferentes quantidades de paradas.
                key=(j,prefer_completion,upper,deficits)
                if key not in scores:
                    position_score=4.0
                    duration=0.
                    for half in range(1,int(upper*2)+1):
                        minutes=half/2
                        benefit=0.; useful=0.
                        for (tid,rate),remaining in zip(rates.items(), deficits):
                            gain=min(remaining,rate*minutes)
                            useful+=gain
                            if prefer_completion:
                                # A reposição ganha valor à medida que se aproxima da dose completa.
                                progress = 1.-(remaining-gain/2)/volume[tid]
                                value = gain*(1.+progress)
                                tolerance = DOSE_TOLERANCE*volume[tid]
                                if remaining > tolerance >= remaining-gain:
                                    value += .25*volume[tid]
                            else:
                                value = gain+.5*(2*remaining*gain-gain*gain)/volume[tid]
                            benefit+=weight[tid]*value
                        # Custos evitam alongar uma parada só para desperdiçar água.
                        score=benefit-.35*max(0.,self.flow*minutes-useful)-.2*minutes
                        if score>position_score:
                            position_score=score;duration=minutes
                    scores[key]=(position_score,duration)
                position_score,duration=scores[key]
                if position_score>best_gain:
                    best_gain=position_score;best=(j,duration)
            return best
        for _ in range(limit):
            best=best_stop()
            if best is None:break
            j,minutes=best;times[j]=minutes;apply(j,minutes)
        saturated = len(times) < limit
        # Reposiciona e redimensiona paradas; não apenas corta um roteiro maior.
        for _ in range(2):
            changed=False
            for old in list(times):
                minutes=times.pop(old);apply(old,-minutes)
                best=best_stop()
                if best is None:
                    changed=True;continue
                j,new_minutes=best;times[j]=new_minutes;apply(j,new_minutes)
                changed |= j!=old or new_minutes!=minutes
            if not changed:break
        return [{k:v for k,v in self.candidates[j].items() if k!='links'}|{'minutes':minutes}
                for j,minutes in times.items()], saturated

    def unsuitable_positions(self):
        # A mesma geometria é reutilizada ao projetar vários dias.
        if not hasattr(self, '_unsuitable_positions'):
            structures = [r | {'w': r['w'] + 2*MIN_EDGE_DISTANCE, 'h': r['h'] + 2*MIN_EDGE_DISTANCE}
                          for r in self.structures]
            blocked = set()
            for p in self.candidates:
                x, y = p['x'], p['y']
                if (min(x, y, self.map['width']-x, self.map['height']-y) < MIN_EDGE_DISTANCE
                        or any(inside(x, y, r) for r in structures)
                        or any(math.hypot(x-t['x'], y-t['y']) < t['w']/2 for t in self.targets)):
                    blocked.add((x, y))
            self._unsuitable_positions = blocked
        return self._unsuitable_positions

    def practical_routes(self, points, due):
        """Avalia o ganho marginal de cada parada na malha fina, já validada."""
        if not hasattr(self, '_fine_rates'):
            self._fine_rates = {}
        rates = self._fine_rates
        needs = [self.balance[t] for t in due]
        tolerances = [DOSE_TOLERANCE*self.by_id[t]['volume_l'] for t in due]
        def quality(amounts):
            return (sum(n-a <= tol for n,a,tol in zip(needs, amounts, tolerances)),
                    sum(min(n,a) for n,a in zip(needs, amounts)))

        stops = list(points)
        amounts = []
        for p in stops:
            key = (p['x'], p['y'])
            if key not in rates:
                credit = {}
                unit = self.flow*self.step**2/(math.pi*self.config['radius']**2)
                for k,(x,y) in enumerate(self.cells):
                    if self.shares[k] and math.hypot(x-key[0], y-key[1]) <= self.config['radius']:
                        for tid,share in self.shares[k]:
                            credit[tid] = credit.get(tid,0.) + share*unit
                rates[key] = credit
            amounts.append([rates[key].get(t,0.)*p['minutes'] for t in due])
        while stops:
            total = list(map(sum, zip(*amounts)))
            score = quality(total)
            without = [quality([a-b for a,b in zip(total, contribution)]) for contribution in amounts]
            gains = [score[1]-q[1] for q in without]
            invalid = {i for i,p in enumerate(stops) if p['minutes'] < MIN_STOP_MINUTES or
                       gains[i]+1e-8 < MIN_USEFUL_SHARE*self.flow*p['minutes']}
            for i,p in enumerate(stops):
                for j in range(i):
                    if math.hypot(p['x']-stops[j]['x'], p['y']-stops[j]['y']) < MIN_STOP_DISTANCE:
                        invalid.add(min((j,i), key=gains.__getitem__))
            if not invalid:
                yield score, stops.copy()
            remove = max(sorted(invalid) or range(len(stops)), key=without.__getitem__)
            stops.pop(remove)
            amounts.pop(remove)

    def forecast_copy(self):
        """Copia o saldo e a água do solo, compartilhando a geometria fixa do mapa."""
        other = copy(self)
        for field in ('balance', 'pending', 'age', 'stored', 'headroom'):
            setattr(other, field, getattr(self, field).copy())
        return other

    def evaluate_points(self, points):
        points, applied, trimmed = verify_and_trim(self, points)
        received = dict.fromkeys(self.balance, 0.)
        for k, depth in enumerate(applied):
            for tid, share in self.shares[k]:
                received[tid] += depth * self.step**2 * share
        return points, applied, trimmed, received

    def solve_limited(self, validator, completed, max_stops=DEFAULT_MAX_STOPS, automatic=False):
        max_stops=validate_max_stops(max_stops)
        reference = validator if self.prioritize_completion else self
        due=reference.due_ids()
        remaining_stops=max(0,max_stops-len(completed))
        excluded={(r['point']['x'],r['point']['y']) for r in completed}
        if automatic:
            if completed:
                excluded.update((p['x'],p['y']) for p in self.candidates if any(
                    math.hypot(p['x']-r['point']['x'], p['y']-r['point']['y']) < MIN_STOP_DISTANCE for r in completed))
            excluded.update(self.unsuitable_positions())
        def quality(result):
            points,_,_,received=result
            useful={tid:min(validator.balance[tid],received[tid]) for tid in due}
            doses=sum(validator.balance[tid]-useful[tid] <= DOSE_TOLERANCE*self.by_id[tid]['volume_l']
                      for tid in due)
            minutes=sum(point['minutes'] for point in points)
            waste=max(0.,self.flow*minutes-sum(useful.values()))
            weighted=sum(liters*(1.+.1*min(reference.age[tid],20)) for tid,liters in useful.items())
            return doses, weighted-.35*waste-.2*minutes

        scores={}
        def trial(limit):
            results=[]
            saturated=True
            for preference in ([True,False] if self.prioritize_completion and due and limit else [False]):
                # Se a busca inicial esgotou as posições, limites maiores repetem a busca.
                points,exhausted=self.choose(limit,excluded,reference.balance,reference.age,due,preference,scores)
                saturated = saturated and exhausted
                results.append(validator.evaluate_points(points))
            return max(results,key=quality), saturated

        if automatic:
            variants={0: ((0,0.),[],0.)}
            due_order=sorted(due)
            for limit in range(1,remaining_stops+1) if due else ():
                (points,_,trimmed,_), saturated=trial(limit)
                for score,stops in validator.practical_routes(points,due_order):
                    count=len(stops)
                    if count not in variants or score>variants[count][0]:
                        variants[count]=(score,stops,trimmed)
                if saturated:
                    break
            best=max(entry[0] for entry in variants.values())
            count=min(n for n,(score,_,_) in variants.items()
                      if score[0]==best[0] and score[1]>=RETAIN_USEFUL_SHARE*best[1])
            _,selected,trimmed=variants[count]
            points,applied,_,received=validator.evaluate_points(selected)
        else:
            result,_=trial(remaining_stops)
            points,applied,trimmed,received=result
        return self.describe_route(validator, completed, max_stops, automatic, due,
                                   (points, applied, trimmed, received))

    def describe_route(self, validator, completed, max_stops, automatic, due, evaluation):
        reference = validator if self.prioritize_completion else self
        remaining_stops = max(0, max_stops-len(completed))
        points, applied, trimmed, received = evaluation
        points = list(points)
        ordered=[];x,y=self.map['width']/2,self.map['height']
        while points:
            nearest=min(points,key=lambda p:(p['x']-x)**2+(p['y']-y)**2)
            points.remove(nearest);ordered.append(nearest);x,y=nearest['x'],nearest['y']
        reports=[];wanted=useful=0.
        for t in validator.enabled:
            tid=t['id']; indices=validator.indices[tid]; need=validator.balance[tid]
            credit=min(need,received[tid]);remaining=max(0.,need-credit)
            if tid in due:wanted+=need;useful+=credit
            reports.append({'id':tid,'number':t.get('treeNo'),'name':t.get('species',t['name']),
                            'due':tid in due,'area':round(len(indices)*validator.step**2,2),
                            'applied_l':round(received[tid],1),'credited_l':round(credit,1),
                            'required_l':round(need,1),'remaining_l':round(remaining,1),
                            'coverage':round(100*credit/need,1) if need>.001 else 100.,
                            'wet_area_percent':round(100*sum(applied[k]>.01 for k in indices)/len(indices),1) if indices else 0.,
                            'waiting_days':reference.age[tid],
                            **dose_indicator(need,received[tid])})
        minutes=sum(p['minutes'] for p in ordered)
        return {'points':ordered,'minutes':minutes,'liters':round(minutes*self.flow,1),
                'flow':self.flow,'flow_estimated':not bool(self.config.get('flow')),
                'unmet_percent':round(100*(wanted-useful)/wanted,1) if wanted else 0.,
                'pending_l':round(wanted-useful,1),'required_l':round(wanted,1),
                'reports':reports,'due_count':len(due),'empty_areas':[t.get('treeNo') for t in self.enabled if not validator.indices[t['id']]],
                'cell_size':self.step,'validation_cell_size':validator.step,'config':self.config,
                'algorithm':VARIABLE_STOPS_VERSION if automatic else (COMPLETE_DOSE_VERSION if self.prioritize_completion else PREVIOUS_ALGORITHM_VERSION),
                'mode':'nine','max_stops':max_stops,
                'remaining_stops':remaining_stops,'completed_stops':len(completed),'concentration_limit':CONCENTRATION,
                'peak_cycle_ratio':round(max((applied[k]/v for k,v in enumerate(validator.cycle_depth) if v>0),default=0),3),
                'trimmed_minutes':trimmed,'area_satisfied_percent':0.,
                'coverage_cells':[{'x':x,'y':y,'ratio':round(applied[k]/validator.cycle_depth[k],2),
                                   'limit_percent':round(100*(validator.stored[k]+applied[k])/validator.capacity[k],1),
                                   'over_limit':validator.stored[k]+applied[k]>validator.capacity[k]+1e-7}
                                  for k,(x,y) in enumerate(validator.cells) if validator.cycle_depth[k]>0 and applied[k]>.01]}


def build_limited(mapped,plants,overrides,events,records,efficiency,requested,today,skipped_dates,
                  max_stops=DEFAULT_MAX_STOPS,assume_completed_from=None,complete_dose_from=None,
                  variable_stops_from=None,day_limits=None,group_stops_from=None):
    max_stops=validate_max_stops(max_stops)
    if mapped['irrigation'].get('distribution')!='uniform':
        raise ValueError('O modo com limite de pontos requer distribuição uniforme do aspersor.')
    targets=targets_for(mapped,plants,overrides)
    model=PlantPlanner(mapped,targets)
    validator=PlantPlanner(mapped,targets,resolution=.1,candidates=False)
    models=[model,validator]
    planning_start=min(today,requested,assume_completed_from) if assume_completed_from else min(today,requested)
    # A referência inicial não desliza com a virada do dia: preserva a sequência
    # dos ciclos presumidos, mesmo depois de 61 dias desde a ativação.
    first=planning_start-timedelta(days=61)
    assumed_days=[]
    by_day={};done={}
    for e in events:by_day.setdefault(e['date'],[]).append(e)
    for r in records:done.setdefault(r['date'],[]).append(r)
    paired_tomorrow = None
    reference_models = reference_plan = None
    unknown=False;day=first
    while day<=requested:
        key=day.isoformat()
        rain_full=False
        for m in models:
            m.prioritize_completion = complete_dose_from is None or day>=complete_dose_from
        if day>first:
            for m in models:m.advance()
        for e in by_day.get(key,[]):
            if e['kind']=='rain':
                if e.get('basis')=='rain_cycle_reference':
                    rain_full=True
                    for m in models:m.full_rain()
                    unknown=False
                elif e.get('amount') is None:unknown=True
                else:
                    for m in models:m.rain(e['amount']*efficiency)
            elif e['kind']=='water':
                for m in models:m.legacy(e)
        completed=done.get(key,[])
        for r in completed:
            for m in models:m.water([r['point']],r['config'],r['flow'])
        if day>=planning_start:
            override=(day_limits or {}).get(key)
            limit = override if override is not None else max_stops
            automatic = variable_stops_from is not None and day >= variable_stops_from
            group_stops = automatic and group_stops_from is not None and day >= group_stops_from
            # A referência segue a sequência sem agrupamento. Uma visita deslocada
            # não deve por si só trocar as prioridades das demais plantas no dia seguinte.
            recorded = bool(completed or by_day.get(key) or key in skipped_dates)
            if recorded:
                reference_models = reference_plan = None
            sources = reference_models or models
            separate = reference_plan or sources[0].solve_limited(sources[1], completed, limit, automatic=automatic)
            carried = paired_tomorrow
            paired_tomorrow = reference_plan = None
            plan = None
            if carried is not None and not (by_day.get(key) or key in skipped_dates):
                plan = remaining_grouped_plan(model, validator, carried, completed)
            if plan is None and reference_models is not None:
                plan = fit_reference(model, validator, sources[1], separate)
                if plan is None:
                    sources = models
                    separate = model.solve_limited(validator, completed, limit, automatic=automatic)
            if plan is None:
                plan = separate
            if group_stops:
                next_key = (day+timedelta(days=1)).isoformat()
                can_group = (carried is None and plan['points'] and not rain_full and key not in skipped_dates
                             and next_key not in skipped_dates and not by_day.get(next_key))
                if can_group or (reference_models is not None and day<requested):
                    reference_models = forecast_after(sources, separate['points'])
                else:
                    reference_models = None
                if can_group:
                    next_limit = (day_limits or {}).get(next_key, max_stops)
                    reference_plan = reference_models[0].solve_limited(reference_models[1], [], next_limit, automatic=True)
                    plan, paired_tomorrow = group_repeated_stops(
                        model, validator, completed, plan, reference_plan, key, next_key)
                plan['algorithm'] = ALGORITHM_VERSION
            plan['day_limit']=override
            assumed=bool(assume_completed_from and assume_completed_from<=day<today
                         and key not in skipped_dates and not rain_full)
            if day==requested:
                plan.update(date=key,targets=targets,map=mapped,forecast=day>today,
                            historical=day<today,unknown_rain=unknown,completed=completed,
                            assumed_completed=assumed,assumed_days=assumed_days)
                return plan
            if key not in skipped_dates and not rain_full:
                for m in models:m.water(plan['points'],model.config,model.flow)
                if assumed and plan['points']:
                    assumed_days.append({'date':key,'points':len(plan['points']),
                                         'minutes':plan['minutes'],'liters':plan['liters']})
        day+=timedelta(days=1)
