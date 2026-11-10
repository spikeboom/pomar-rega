"""Heurística espacial com orçamento explícito de aplicação por célula."""
import math

ALGORITHM_VERSION = 'spatial-v3-uniform'
NEW_STOP_COST_L = 4.
EXCESS_ALLOWANCE = .5  # Margem de projeto; não é um limite agronômico medido.


def optimize(model, demand):
    from planner import density
    count=len(model.cells)
    applied=[0.]*count
    times=[0.]*len(model.candidates)
    limits=model.headroom
    # Incrementos pequenos nos pontos em uso; blocos para avaliar novas paradas.
    quantum=.5
    budget=0.
    contributions={}

    def increment(j, step):
        key=(j,times[j],step)
        if key not in contributions:
            c=model.candidates[j]
            contributions[key]=[(k,model.flow*(density(r,times[j]+step,model.config)-density(r,times[j],model.config))) for k,r in c['links']]
        return contributions[key]

    while budget<720:
        best=None
        best_score=0.
        for j,candidate in enumerate(model.candidates):
            if times[j]>=90:
                continue
            for step in ([quantum] if times[j] else [2.,4.]):
                if times[j]+step>90 or budget+step>720:
                    continue
                delta=increment(j,step)
                gain=0.
                valid=True
                for k,v in delta:
                    if applied[k]+v>limits[k]+1e-8:
                        valid=False
                        break
                    remaining=max(0.,demand[k]-applied[k])
                    # Ganho relativo quadrático privilegia células mais deficitárias.
                    if demand[k]>0:
                        gain+=(remaining**2-max(0.,remaining-v)**2)/demand[k]
                    # Penaliza toda aplicação acima do déficit, mesmo dentro do teto.
                    excess=max(0.,applied[k]+v-demand[k])-max(0.,applied[k]-demand[k])
                    gain-=.65*excess
                if not valid:
                    continue
                # Custo de uma mudança de posição equivalente a três minutos.
                score=(gain*model.step**2-(NEW_STOP_COST_L if not times[j] else 0.))/(step+(3. if not times[j] else 0.))
                if score>best_score:
                    best_score=score
                    best=(j,step,delta)
        if best is None or best_score<.015:
            break
        j,step,delta=best
        for k,v in delta:
            applied[k]+=v
        times[j]+=step
        budget+=step
    # Trocas locais: revisa posições já escolhidas em vez de só acrescentar água.
    def contribution(j, minutes):
        return {k:model.flow*density(r,minutes,model.config) for k,r in model.candidates[j]['links']}
    def loss(k,a):
        d=demand[k]
        return ((max(0.,d-a)**2/d) if d>0 else 0.)+.65*max(0.,a-d)
    for sweep in range(3):
        improved=False
        for old in [j for j,t in enumerate(times) if t]:
            if not times[old]:continue
            old_values=contribution(old,times[old])
            best=None
            best_gain=.01
            origin=model.candidates[old]
            for new,dest in enumerate(model.candidates):
                if new==old or math.hypot(dest['x']-origin['x'],dest['y']-origin['y'])>1.:continue
                for adjustment in [0.,-1.,1.]:
                    minutes=times[new]+times[old]+adjustment
                    if minutes<=0 or minutes>90 or sum(times)-times[old]-times[new]+minutes>720:continue
                    new_values=contribution(new,minutes)
                    previous=contribution(new,times[new]) if times[new] else {}
                    keys=old_values.keys()|new_values.keys()|previous.keys()
                    updates={k:applied[k]-old_values.get(k,0)-previous.get(k,0)+new_values.get(k,0) for k in keys}
                    if any(v>limits[k]+1e-8 for k,v in updates.items()):continue
                    gain=sum(loss(k,applied[k])-loss(k,v) for k,v in updates.items())*model.step**2
                    if times[new]:gain+=NEW_STOP_COST_L
                    if gain>best_gain:
                        best_gain=gain;best=(new,minutes,updates)
            if best:
                new,minutes,updates=best
                for k,v in updates.items():applied[k]=max(0.,v)
                times[old]=0.;times[new]=minutes;improved=True
        if not improved:break
    return [{k:v for k,v in c.items() if k!='links'}|{'minutes':times[j]}
            for j,c in enumerate(model.candidates) if times[j]>0]


def verify_and_trim(model, points):
    """Verificação independente na malha fina; reduz tempos que violam o teto."""
    from planner import density
    points=[dict(p) for p in points]
    links=[[(k,math.hypot(x-p['x'],y-p['y'])) for k,(x,y) in enumerate(model.cells)
            if math.hypot(x-p['x'],y-p['y'])<=model.config['radius'] and math.isfinite(model.headroom[k])]
           for p in points]
    contributions=[{k:model.flow*density(r,p['minutes'],model.config) for k,r in link}
                   for p,link in zip(points,links)]
    applied=[0.]*len(model.cells)
    for contribution in contributions:
        for k,v in contribution.items():applied[k]+=v
    trimmed=0.
    while True:
        violating=[k for k,v in enumerate(applied) if v>model.headroom[k]+1e-7]
        if not violating:break
        k=max(violating,key=lambda k:applied[k]-model.headroom[k])
        j=max(range(len(points)),key=lambda j:contributions[j].get(k,0.))
        old=points[j]['minutes']
        if old<=0:raise ValueError('Não foi possível verificar o teto espacial.')
        points[j]['minutes']=max(0.,old-.5)
        trimmed+=old-points[j]['minutes']
        for cell,r in links[j]:
            new=model.flow*density(r,points[j]['minutes'],model.config)
            applied[cell]+=new-contributions[j][cell]
            contributions[j][cell]=new
    return [p for p in points if p['minutes']>0],applied,trimmed
