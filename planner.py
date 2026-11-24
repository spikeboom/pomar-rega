"""Planejamento espacial aproximado. Metas locais são hipóteses, não prescrições."""
from datetime import date, timedelta
import math
from functools import lru_cache
from spatial_optimizer import optimize, verify_and_trim, EXCESS_ALLOWANCE, ALGORITHM_VERSION


def smoothstep(a,b,x):
    t=max(0.,min(1.,(x-a)/(b-a)))
    return t*t*(3-2*t)


def weight(r, radius, bands, contrast, margin):
    if margin <= 0:
        return contrast if any(a<=r<=b for a,b in bands) else 1.
    membership=max(smoothstep(a-margin,a+margin,r)*(1. if b>=radius else 1-smoothstep(b-margin,b+margin,r)) for a,b in bands)
    return 1+(contrast-1)*membership


@lru_cache(maxsize=128)
def normalization(radius,bands,contrast,margin):
    n=512
    return sum(weight((j+.5)*radius/n,radius,bands,contrast,margin)*2*math.pi*(j+.5)*radius/n*radius/n for j in range(n))


@lru_cache(maxsize=100000)
def profile(r,radius,bands,contrast,margin):
    return weight(r,radius,bands,contrast,margin)/normalization(radius,bands,contrast,margin)


def density(r, minutes, config):
    if r > config['radius'] or minutes <= 0:
        return 0.
    area=math.pi*config['radius']**2
    if config.get('distribution')=='uniform':
        return minutes/area
    p=profile(r,config['radius'],tuple(tuple(b) for b in config['bands']),config['contrast'],config.get('margin',.15))
    mix=1.
    if config['redistribute']:
        mix=.35+.65*config['tau']/minutes*(-math.expm1(-minutes/config['tau']))
    return minutes*((1-mix)/area+mix*p)


def inside(x, y, item):
    a = -item['rotation']*math.pi/180
    dx, dy = x-item['x'], y-item['y']
    return abs(dx*math.cos(a)-dy*math.sin(a)) <= item['w']/2 and abs(dx*math.sin(a)+dy*math.cos(a)) <= item['h']/2


def targets_for(map_data, plants, overrides):
    profiles = {p['name']: p for p in plants}
    result = []
    for tree in map_data['items']:
        if tree['type'] != 'circle':
            continue
        species = tree.get('species', '')
        reference = species if species in profiles else 'Abacateiro' if tree.get('treeNo') == 21 else 'Goiabeira'
        p = profiles.get(reference, {'volume_l':100, 'interval_days':3, 'area_m2':6})
        values = {'volume_l':p['volume_l'], 'interval_days':p['interval_days'], 'area_m2':p['area_m2'],
                  'enabled':tree.get('condition') != 'toco'}
        if tree.get('treeNo') == 14:
            values.update(volume_l=60, interval_days=3, area_m2=3)
        values.update(overrides.get(tree['id'], {}))
        result.append({**tree, **values, 'reference':reference,
                       'target_mm':values['volume_l']/values['area_m2']})
    return result


class Planner:
    def __init__(self, map_data, targets, resolution=.2, candidates=True):
        self.map = map_data
        self.config = map_data['irrigation']
        self.flow = self.config.get('flow') or 10.
        self.targets = targets
        self.forced = set()
        self.structures = [i for i in map_data['items'] if i['type'] == 'rect']
        self.step = max(resolution, math.sqrt(map_data['width']*map_data['height']/(24000 if resolution<.2 else 6000)))
        self.cells = []
        for iy in range(math.ceil(map_data['height']/self.step)):
            for ix in range(math.ceil(map_data['width']/self.step)):
                x, y = (ix+.5)*self.step, (iy+.5)*self.step
                if x < map_data['width'] and y < map_data['height'] and not any(inside(x,y,r) for r in self.structures):
                    self.cells.append((x,y))
        self.indices = {t['id']:[k for k,(x,y) in enumerate(self.cells)
                               if (x-t['x'])**2+(y-t['y'])**2 <= t['area_m2']/math.pi]
                        for t in targets if t['enabled']}
        self.debt = {t['id']:{k:t['target_mm'] for k in self.indices[t['id']]}
                     for t in targets if t['enabled']}
        self.set_headroom()
        self.candidates = []
        if not candidates:
            self.base_rates=[]
            return
        spacing = max(.5, math.sqrt(map_data['width']*map_data['height']/1200))
        nx = math.ceil(map_data['width']/spacing)
        active = set(k for indices in self.indices.values() for k in indices)
        for iy in range(math.ceil(map_data['height']/spacing)):
            for ix in range(nx):
                x,y = (ix+.5)*spacing, (iy+.5)*spacing
                if x >= map_data['width'] or y >= map_data['height'] or any(inside(x,y,r) for r in self.structures):
                    continue
                if any(math.hypot(x-t['x'], y-t['y']) < .2 for t in targets):
                    continue
                links = [(k, math.hypot(cx-x,cy-y)) for k,(cx,cy) in enumerate(self.cells)
                         if k in active and math.hypot(cx-x,cy-y) <= self.config['radius']]
                if links:
                    self.candidates.append({'id':f'P{iy*nx+ix+1:04d}', 'x':round(x,3),'y':round(y,3), 'links':links})
        self.base_rates = [[(k,self.flow*density(r,1,self.config)) for k,r in c['links']] for c in self.candidates]

    def set_headroom(self):
        self.headroom=[float('inf')]*len(self.cells)
        self.cycle_depth=[0.]*len(self.cells)
        for t in self.targets:
            for k,v in self.debt.get(t['id'],{}).items():
                cap=v+EXCESS_ALLOWANCE*t['target_mm']
                self.headroom[k]=cap if not math.isfinite(self.headroom[k]) else max(self.headroom[k],cap)
                self.cycle_depth[k]=max(self.cycle_depth[k],t['target_mm'])

    def water(self, points, config, flow):
        applications = [sum(flow*density(math.hypot(x-p['x'],y-p['y']),p['minutes'],config) for p in points) for x,y in self.cells]
        for k,v in enumerate(applications):
            self.headroom[k]=max(0.,self.headroom[k]-v)
        for debts in self.debt.values():
            for k in debts:
                debts[k] = max(0.,debts[k]-applications[k])

    def advance(self):
        for t in self.targets:
            for k in self.debt.get(t['id'], {}):
                self.debt[t['id']][k] = min(t['target_mm'], self.debt[t['id']][k]+t['target_mm']/t['interval_days'])

    def rain(self, mm):
        for debts in self.debt.values():
            for k in debts:
                debts[k] = max(0., debts[k]-mm)

    def full_rain(self):
        # Referência assumida de ciclo reposto, sem inventar uma medição em mm.
        for debts in self.debt.values():
            for k in debts:
                debts[k] = 0.

    def legacy(self, event):
        # Os três indivíduos identificáveis do calendário antigo; bananeira sem indivíduo conhecido.
        number = {2:19,3:20,4:15}.get(event.get('plant_id'))
        for t in self.targets:
            if t.get('treeNo') != number or number is None:
                continue
            debts = self.debt.get(t['id'], {})
            mm = (event.get('amount') or 0)/(max(1,len(debts))*self.step**2)
            for k in debts:
                debts[k] = 0. if event.get('basis') == 'cycle_reference' else max(0.,debts[k]-mm)

    def solve(self, validator=None):
        due = [t for t in self.targets if t['enabled'] and (
            not self.debt[t['id']] or (t['id'] in self.forced and sum(self.debt[t['id']].values()) > .03*t['target_mm']*len(self.debt[t['id']])) or sum(self.debt[t['id']].values())/len(self.debt[t['id']]) >= .9*t['target_mm'])]
        demand = [0.]*len(self.cells)
        for t in due:
            for k,v in self.debt[t['id']].items():
                demand[k] = max(demand[k],v)
        points=optimize(self,demand)
        checked=validator or self
        points,_,trimmed=verify_and_trim(checked,points)
        ordered=[]
        x,y=self.map['width']/2,self.map['height']
        while points:
            best=min(points,key=lambda p:(p['x']-x)**2+(p['y']-y)**2)
            points.remove(best);ordered.append(best);x,y=best['x'],best['y']
        applied=[sum(self.flow*density(math.hypot(cx-p['x'],cy-p['y']),p['minutes'],self.config) for p in ordered) for cx,cy in checked.cells]
        hits=[sum(math.hypot(cx-p['x'],cy-p['y'])<=self.config['radius'] for p in ordered) for cx,cy in checked.cells]
        due_ids={t['id'] for t in due}
        demand=[0.]*len(checked.cells)
        for tid in due_ids:
            for k,v in checked.debt.get(tid,{}).items():demand[k]=max(demand[k],v)
        wanted=sum(demand)
        residual=[max(0.,d-v) for d,v in zip(demand,applied)]
        report=[]
        for t in self.targets:
            indices=checked.indices.get(t['id'],[])
            report.append({'id':t['id'],'number':t.get('treeNo'),'name':t.get('species',t['name']),
                           'due':t['id'] in due_ids,'area':round(len(indices)*checked.step**2,2),
                           'applied_l':round(sum(applied[k] for k in indices)*checked.step**2,1),
                           'coverage':round(100*sum(applied[k] >= checked.debt[t['id']][k]-.5 for k in indices)/len(indices),1) if indices else 0})
        target_cells=[k for k,v in enumerate(demand) if v>0]
        peak=max((applied[k]/checked.cycle_depth[k] for k in range(len(applied)) if checked.cycle_depth[k]>0),default=0.)
        return {'points':ordered,'minutes':sum(p['minutes'] for p in ordered),
                'flow':self.flow,'flow_estimated':not bool(self.config.get('flow')),
                'liters':round(sum(p['minutes'] for p in ordered)*self.flow,1),
                'unmet_percent':round(100*sum(residual)/wanted,1) if wanted else 0,
                'overlap_m2':round(sum(h>1 for h in hits)*checked.step**2,2),
                'reports':report,'due_count':len(due),'empty_areas':[t.get('treeNo') for t in due if not checked.indices[t['id']]],
                'cell_size':self.step,'validation_cell_size':checked.step,'config':self.config,
                'algorithm':ALGORITHM_VERSION,'excess_allowance':EXCESS_ALLOWANCE,
                'peak_cycle_ratio':round(peak,3),'trimmed_minutes':trimmed,
                'excess_l':round(sum(max(0.,applied[k]-demand[k]) for k in target_cells)*checked.step**2,1),
                'area_satisfied_percent':round(100*sum(applied[k]>=demand[k]-.5 for k in target_cells)/len(target_cells),1) if target_cells else 100.,
                'coverage_cells':[{'x':checked.cells[k][0],'y':checked.cells[k][1], 'ratio':round(applied[k]/demand[k],2)} for k in target_cells]}


def build_plan(map_data, plants, overrides, events, records, rain_efficiency, requested, today=None,
               skipped_dates=(), mode='uniform', max_stops=None, assume_completed_from=None, complete_dose_from=None, variable_stops_from=None, day_limits=None, group_stops_from=None):
    today=today or date.today()
    if requested < date(2000,1,1) or requested > today+timedelta(days=60):
        raise ValueError('Escolha uma data desde 2000 até os próximos 60 dias.')
    if mode not in ('uniform','nine'):
        raise ValueError('Modo de planejamento inválido.')
    if mode=='nine':
        from limited_planner import build_limited, DEFAULT_MAX_STOPS
        return build_limited(map_data,plants,overrides,events,records,rain_efficiency,requested,today,set(skipped_dates),
                             DEFAULT_MAX_STOPS if max_stops is None else max_stops,assume_completed_from,complete_dose_from,
                             variable_stops_from,day_limits,group_stops_from)
    skipped_dates=set(skipped_dates)
    targets=targets_for(map_data, plants, overrides)
    model=Planner(map_data,targets)
    validator=Planner(map_data,targets,resolution=.1,candidates=False)
    models=[model,validator]
    # Mais que o maior intervalo permitido: eventos mais antigos já perderam crédito no saldo limitado.
    planning_start=min(today,requested,assume_completed_from) if assume_completed_from else min(today,requested)
    # A referência inicial não desliza com a virada do dia: preserva a sequência
    # dos ciclos presumidos, mesmo depois de 61 dias desde a ativação.
    first=planning_start-timedelta(days=61)
    assumed_days=[]
    by_date={}
    for e in events:
        by_date.setdefault(e['date'],[]).append(e)
    done={}
    for r in records:
        done.setdefault(r['date'],[]).append(r)
    day=first
    unknown_rain=False
    while day<=requested:
        rain_full=False
        if day>first:
            for m in models:m.advance()
        for e in by_date.get(day.isoformat(),[]):
            if e['kind']=='rain':
                if e.get('basis')=='rain_cycle_reference':
                    rain_full=True
                    for m in models:m.full_rain()
                    unknown_rain=False
                elif e.get('amount') is None:unknown_rain=True
                else:
                    for m in models:m.rain(e['amount']*rain_efficiency)
            elif e['kind']=='water':
                for m in models:m.legacy(e)
        for m in models:
            m.forced=set()
            m.set_headroom()
        for r in done.get(day.isoformat(),[]):
            for m in models:
                m.forced.update(r.get('due_ids',[]))
                m.water([r['point']],r['config'],r['flow'])
        if day>=planning_start:
            plan=model.solve(validator=validator)
            assumed=bool(assume_completed_from and assume_completed_from<=day<today
                         and day.isoformat() not in skipped_dates and not rain_full)
            if day==requested:
                plan.update(date=day.isoformat(),targets=targets,map=map_data,mode='uniform',
                            forecast=day>today,historical=day<today,unknown_rain=unknown_rain,
                            completed=done.get(day.isoformat(),[]),assumed_completed=assumed,
                            assumed_days=assumed_days)
                return plan
            if day.isoformat() not in skipped_dates and not rain_full:
                for m in models:m.water(plan['points'],model.config,model.flow)
                if assumed and plan['points']:
                    assumed_days.append({'date':day.isoformat(),'points':len(plan['points']),
                                         'minutes':plan['minutes'],'liters':plan['liters']})
        day+=timedelta(days=1)
