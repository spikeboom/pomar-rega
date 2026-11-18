'use strict';
(() => {
 const el=id=>document.getElementById(id), escape=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const nf=n=>Number(n).toLocaleString('pt-BR',{maximumFractionDigits:2});
 const coverageBands=[
  {limit:.3,color:'#d98b75',range:'<30%',label:'Reposição baixa'},
  {limit:.6,color:'#e3bd72',range:'30–59%',label:'Reposição parcial'},
  {limit:.9,color:'#c7d38c',range:'60–89%',label:'Reposição parcial'},
  {limit:1.1,inclusive:true,color:'#7bb287',range:'90–110%',label:'Próximo da meta'},
  {limit:1.5,inclusive:true,color:'#82b8d5',range:'>110–150%',label:'Acima da meta'},
  {limit:Infinity,color:'#aa8dbb',range:'>150%',label:'Muito acima da meta'}
 ];
 const partialCoverageBands=[
  {limit:.5,inclusive:true,color:'#deedf6',range:'até 50%',label:'Aplicação local até metade da referência uniforme'},
  {limit:1,inclusive:true,color:'#a9cee4',range:'>50–100%',label:'Aplicação local até a referência uniforme'},
  {limit:1.5,inclusive:true,color:'#72aacb',range:'>100–150%',label:'Aplicação local de 1 a 1,5 vez a referência uniforme'},
  {limit:2,inclusive:true,color:'#3f82aa',range:'>150–200%',label:'Aplicação local de 1,5 a 2 vezes a referência uniforme'},
  {limit:Infinity,color:'#d46e59',range:'>200% · alerta',label:'Acima do limite local do modelo'}
 ];
 // A dose avança em matiz e escurece: amarelo → verdes → azul.
 const doseStyles={
  low:{color:'#dccb78',label:'Dose baixa'},
  partial_low:{color:'#b4bc66',label:'Dose parcial'},
  partial_high:{color:'#7aa568',label:'Dose parcial'},
  near:{color:'#3d8e83',label:'Próxima da dose prevista'},
  met:{color:'#3d8e83',label:'Dose prevista atendida'},
  excess:{color:'#4b6c9f',label:'Acima da dose prevista'},
  no_need:{color:'#bfc3c5',label:'Sem dose pendente'}
 };
 const doseLegend=[['low','<30%'],['partial_low','30–59%'],['partial_high','60–89%'],['near','90–100%'],['excess','>100% · acima'],['no_need','Sem pendência']];
 let mapLayer='plants',selectedPoint=null,selectedPlant=null;
 const soilView=()=>plan?.mode!=='nine'||mapLayer==='soil';
 const coverageScale=()=>plan?.mode==='nine'?partialCoverageBands:coverageBands;
 const doseStyle=r=>doseStyles[r.dose_status]||doseStyles.no_need;
 const doseText=r=>`${r.number} · ${r.name}: ${nf(r.applied_l)} L atribuídos / ${nf(r.required_l)} L pendentes${r.dose_percent==null?'':` (${nf(r.dose_percent)}%)`}. ${r.excess_l>0?`${nf(r.excess_l)} L acima da dose prevista.`:r.remaining_l>0?`Faltam ${nf(r.remaining_l)} L.`:'Sem dose pendente.'} Área molhada: ${nf(r.wet_area_percent)}%.`;
 function showPlant(r){const readout=el('route-dose-readout');readout.textContent=doseText(r);readout.style.setProperty('--dose-color',doseStyle(r).color)}
 function updatePlantSelection(){
  for(const marker of el('route-map').querySelectorAll('[data-plant]'))marker.setAttribute('aria-pressed',String(marker.dataset.plant===selectedPlant));
  for(const area of el('route-map').querySelectorAll('[data-tree-area]'))area.classList.toggle('selected-tree-area',area.dataset.treeArea===selectedPlant);
 }
 function selectPlant(report){selectedPlant=report.id;updatePlantSelection();showPlant(report)}
 function restoreDoseReadout(){
  const selected=plan.reports.find(r=>r.id===selectedPlant);
  if(selected){showPlant(selected);return}
  const readout=el('route-dose-readout');readout.textContent=readout.dataset.hint;readout.style.removeProperty('--dose-color');
 }
 function renderMapLegend(){
  const partial=plan.mode==='nine',soil=soilView();
  el('route-map-layers')?.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.layer===mapLayer)));
  el('route-coverage-caption').textContent=partial?(soil?'Aplicação no solo · 100% = referência uniforme em L/m²':'Dose por planta · litros atribuídos ÷ dose pendente'):'Reposição por trecho · soma de todas as paradas restantes';
  el('route-map-legend').innerHTML=partial&&!soil?doseLegend.map(([key,label])=>`<span class="${key==='no_need'?'route-legend-neutral':''}" title="${doseStyles[key].label}"><i style="background:${doseStyles[key].color}" aria-hidden="true"></i>${label}</span>`).join(''):coverageScale().map(b=>`<span title="${b.label}"><i style="background:${b.color}" aria-hidden="true"></i>${b.range}</span>`).join('');
  const readout=el('route-dose-readout');
  readout.dataset.hint=partial?(soil?'Toque no solo para ver concentração e uso do limite local. Isso não indica a dose total da planta.':'Clique no número da árvore para fixar seus dados. Losangos P1, P2… são as paradas.'):'Passe o mouse ou toque no solo para ver o percentual da meta.';
  restoreDoseReadout();
 }

 const coverageBand=ratio=>coverageScale().find(b=>b.inclusive?ratio<=b.limit:ratio<b.limit);
 let plan=null,busy=false,sequence=0,preferencesReady=false,savedStopLimit=9,savedRadius=1.43,savedFlow=null;
 const routeControls=['route-build','route-date','route-prev','route-next','route-today','route-mode'];
 function setControlsBusy(disabled){for(const id of routeControls)el(id).disabled=disabled;el('route-max-stops').disabled=disabled||!preferencesReady;el('route-radius').disabled=disabled||!preferencesReady;el('route-flow').disabled=disabled||!preferencesReady;el('route-day-correction').querySelectorAll('button').forEach(b=>b.disabled=disabled||b.dataset.unavailable==='true')}
 function syncLimitControl(){
  el('route-limit-control').hidden=el('route-mode').value!=='nine';
  el('route-max-stops').value=savedStopLimit;
  el('route-mode').querySelector('[value="nine"]').textContent=`Alternativo · até ${savedStopLimit} pontos/dia`;
 }

 const today=()=>{const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`};
 const request=async(path,data)=>{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});const v=await r.json();if(!r.ok)throw Error(v.error||'Falha ao calcular.');return v};
 try{el('route-mode').value=localStorage.getItem('pomar-route-mode')==='uniform'?'uniform':'nine'}catch{el('route-mode').value='nine'}
 syncLimitControl();
 el('route-date').value=today();el('route-date').min='2000-01-01';const end=new Date();end.setDate(end.getDate()+60);el('route-date').max=`${end.getFullYear()}-${String(end.getMonth()+1).padStart(2,'0')}-${String(end.getDate()).padStart(2,'0')}`;
 async function build(){if(busy)return;busy=true;const seq=++sequence;setControlsBusy(true);el('route-day-status').querySelectorAll('input').forEach(i=>i.disabled=true);el('route-error').textContent='Calculando cobertura e interseções…';try{const value=await request('/api/route/build',{date:el('route-date').value,mode:el('route-mode').value});if(seq!==sequence)return;plan=value;savedStopLimit=value.preferences?.max_stops??value.max_stops??9;savedRadius=value.config.radius;el('route-radius').value=Number((savedRadius*100).toFixed(6));el('route-radius-status').textContent='Salvo no projeto';savedFlow=value.config.flow??null;el('route-flow').value=Number(value.flow.toFixed(2));el('route-flow-status').textContent=savedFlow==null?'Padrão provisório: 10':'Salvo no projeto';preferencesReady=true;syncLimitControl();el('route-limit-status').textContent=savedStopLimit===9?'Padrão: 9 · salvo':'Salvo no projeto';render();el('route-error').textContent=''}catch(e){el('route-error').textContent=e.message}finally{busy=false;setControlsBusy(false);if(plan)renderDayStatus()}}
 window.openSprinklerRoute=()=>{if(!plan&&!busy)build()};
 window.invalidateSprinklerRoute=()=>{plan=null;if(!el('roteiro').hidden&&!busy)build()};
 for(const [id,delta]of [['route-prev',-1],['route-next',1]])el(id).onclick=()=>{const d=new Date(el('route-date').value+'T12:00:00');d.setDate(d.getDate()+delta);const next=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;if(next<el('route-date').min||next>el('route-date').max)return;el('route-date').value=next;el('route-date').onchange()};
 el('route-build').onclick=build;el('route-date').onchange=()=>{plan=null;el('route-result').replaceChildren();el('route-day-status').hidden=true;el('route-day-correction').hidden=true;build()};
 el('route-mode').onchange=()=>{try{localStorage.setItem('pomar-route-mode',el('route-mode').value)}catch{}syncLimitControl();el('route-date').onchange()};
 el('route-max-stops').oninput=()=>{el('route-limit-status').textContent='Enter ou sair para salvar'};
 el('route-max-stops').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();e.target.blur()}};
 el('route-max-stops').onchange=async()=>{
  const input=el('route-max-stops');if(busy||!preferencesReady)return;
  if(!input.reportValidity()){el('route-limit-status').textContent='Use um inteiro de 1 a 50';return}
  if(input.valueAsNumber===savedStopLimit){el('route-limit-status').textContent='Salvo no projeto';return}
  busy=true;setControlsBusy(true);el('route-day-status').querySelectorAll('input').forEach(i=>i.disabled=true);
  el('route-limit-status').textContent='Salvando…';
  try{
   const result=await request('/api/route/preferences',{max_stops:input.valueAsNumber});
   savedStopLimit=result.max_stops;syncLimitControl();el('route-limit-status').textContent='Salvo no projeto';
   plan=null;el('route-result').replaceChildren();el('route-day-status').hidden=true;el('route-day-correction').hidden=true;busy=false;await build();
  }catch(error){input.value=savedStopLimit;el('route-limit-status').textContent='Não foi salvo';el('route-error').textContent=error.message}
  finally{busy=false;setControlsBusy(false);renderDayStatus()}
 };
 el('route-radius').oninput=()=>{el('route-radius-status').textContent='Enter ou sair para salvar'};
 el('route-radius').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();e.target.blur()}};
 el('route-radius').onchange=async()=>{
  const input=el('route-radius');if(busy||!preferencesReady)return;
  if(!input.reportValidity()){el('route-radius-status').textContent='Use de 10 a 2000 cm';return}
  if(input.valueAsNumber/100===savedRadius){el('route-radius-status').textContent='Salvo no projeto';return}
  busy=true;setControlsBusy(true);el('route-day-status').querySelectorAll('input').forEach(i=>i.disabled=true);
  el('route-radius-status').textContent='Salvando…';
  try{
   const result=await request('/api/route/sprinkler',{radius_cm:input.valueAsNumber});
   savedRadius=result.radius;input.value=Number((savedRadius*100).toFixed(6));el('route-radius-status').textContent='Salvo no projeto';
   el('map-frame').contentWindow?.syncSavedSprinkler?.(result);
   plan=null;el('route-result').replaceChildren();el('route-day-status').hidden=true;el('route-day-correction').hidden=true;busy=false;await build();
  }catch(error){input.value=Number((savedRadius*100).toFixed(6));el('route-radius-status').textContent='Não foi salvo';el('route-error').textContent=error.message}
  finally{busy=false;setControlsBusy(false);renderDayStatus()}
 };
 el('route-flow').oninput=()=>{el('route-flow-status').textContent='Enter ou sair para salvar'};
 el('route-flow').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();e.target.blur()}};
 el('route-flow').onchange=async()=>{
  const input=el('route-flow');if(busy||!preferencesReady)return;
  if(!input.reportValidity()){el('route-flow-status').textContent='Use de 0,01 a 200 L/min';return}
  if(savedFlow!=null&&input.valueAsNumber===Number(savedFlow.toFixed(2))){el('route-flow-status').textContent='Salvo no projeto';return}
  busy=true;setControlsBusy(true);el('route-day-status').querySelectorAll('input').forEach(i=>i.disabled=true);
  el('route-flow-status').textContent='Salvando…';
  try{
   const result=await request('/api/route/sprinkler',{flow_lpm:input.valueAsNumber});
   savedFlow=result.flow;input.value=Number(savedFlow.toFixed(2));el('route-flow-status').textContent='Salvo no projeto';
   el('map-frame').contentWindow?.syncSavedSprinkler?.(result);
   plan=null;el('route-result').replaceChildren();el('route-day-status').hidden=true;el('route-day-correction').hidden=true;busy=false;await build();
  }catch(error){input.value=Number((savedFlow??10).toFixed(2));el('route-flow-status').textContent='Não foi salvo';el('route-error').textContent=error.message}
  finally{busy=false;setControlsBusy(false);renderDayStatus()}
 };
 el('route-for-day').onclick=()=>{const selected=document.querySelector('.day.selected');if(selected&&selected.dataset.day>=el('route-date').min&&selected.dataset.day<=el('route-date').max)el('route-date').value=selected.dataset.day;else el('route-date').value=today();plan=null;build()};
 el('route-today').onclick=()=>{el('route-date').value=today();el('route-date').onchange()};
 let calendarDay=today();
 function checkDayRollover(){
  const next=today();if(next===calendarDay||busy)return;
  if(el('route-date').value===calendarDay)el('route-date').value=next;
  calendarDay=next;
  const end=new Date();end.setDate(end.getDate()+60);el('route-date').max=`${end.getFullYear()}-${String(end.getMonth()+1).padStart(2,'0')}-${String(end.getDate()).padStart(2,'0')}`;
  plan=null;el('route-result').replaceChildren();el('route-day-status').hidden=true;el('route-day-correction').hidden=true;
  if(!el('roteiro').hidden)build();
 }
 window.addEventListener('focus',checkDayRollover);setInterval(checkDayRollover,60000);

 let correctionNotice=null;
 function renderDayCorrection(){
  const host=el('route-day-correction'),c=plan?.day_correction;
  if(!plan||plan.forecast||!c||(!c.record_count&&!c.undo_id)){host.hidden=true;return}
  const open=host.dataset.date===plan.date&&host.querySelector('details')?.open;
  const label=new Date(plan.date+'T12:00:00').toLocaleDateString('pt-BR');
  host.hidden=false;host.dataset.date=plan.date;
  host.innerHTML=`<details class="route-correction" ${open?'open':''}><summary>Corrigir raio e vazão deste dia</summary>
   <p><strong>${label}</strong> · ${c.record_count} parada(s) confirmada(s). Aplicar <strong>${nf(c.radius*100)} cm e ${nf(c.flow)} L/min${c.flow_estimated?' (padrão provisório)':''}</strong>, conforme os valores salvos no topo.</p>
   <p>Total estimado das confirmadas: <strong>${nf(c.liters_before)} → ${nf(c.liters_after)} L</strong>. Posições e minutos são mantidos; cobertura, saldo e próximas datas serão recalculados.</p>
   <div class="route-correction-actions"><button class="button primary" data-correct-day data-unavailable="${!c.different_count}" ${busy||!c.different_count?'disabled':''}>${c.different_count?`Aplicar a ${c.different_count} parada(s) deste dia`:'Confirmadas já usam esses valores'}</button>${c.undo_id?`<button class="button light" data-undo-correction="${c.undo_id}" ${busy?'disabled':''}>Desfazer última correção</button>`:''}</div>
   ${c.undo_id?'<p>Desfazer restaura os valores anteriores dos registros; os campos do topo continuam como estão.</p>':''}
   <p class="route-correction-message" role="status">${correctionNotice?.date===plan.date?escape(correctionNotice.text):''}</p>
  </details>`;
 }
 el('route-day-correction').onclick=async e=>{
  const apply=e.target.closest('[data-correct-day]'),undo=e.target.closest('[data-undo-correction]');
  if((!apply&&!undo)||!plan||busy)return;
  const day=plan.date,payload={date:day,basis_token:plan.basis_token};
  if(undo)payload.correction_id=Number(undo.dataset.undoCorrection);
  busy=true;setControlsBusy(true);renderDayStatus();el('route-error').textContent='';
  try{
   const result=await request(undo?'/api/route/undo-correction':'/api/route/correct-day',payload);
   correctionNotice={date:day,text:undo?`Correção desfeita: ${result.restored} registro(s) restaurado(s).`:`${result.changed} parada(s) corrigida(s). As próximas datas usarão esses registros corrigidos.`};
   busy=false;await build();if(typeof load==='function')await load();
  }catch(error){el('route-error').textContent=error.message}
  finally{busy=false;setControlsBusy(false);renderDayStatus()}
 };
 function renderDayStatus(){
  renderDayCorrection();
  if(!plan){el('route-day-status').hidden=true;el('route-day-correction').hidden=true;return}
  const d=plan.day_status||{},future=plan.forecast;
  const dateLabel=new Date(plan.date+'T12:00:00').toLocaleDateString('pt-BR');
  const automatic=plan.policy?.assume_completed_from&&plan.date>=plan.policy.assume_completed_from;
  const automaticHelp=automatic?'Sem marcações, o roteiro conta como realizado ao encerrar o dia. “Choveu” repõe tudo, mesmo junto de “Não reguei”.':'';
  const help=future?'As marcações ficam disponíveis quando o dia chegar.':d.has_watering?'Há rega registrada neste dia. Para marcar “Não reguei”, desfaça o registro incorreto.':d.rain_mm!=null?`Chuva medida: ${nf(d.rain_mm)} mm. Esse valor está preservado.`:d.rain_unknown?'Há chuva sem medida registrada. Marque a opção para considerá-la uma rega completa.':'Chuva repõe o ciclo de todas as árvores. “Não reguei” indica que você não usou a mangueira. Pode marcar os dois.';
  el('route-day-status').hidden=false;
  el('route-day-status').innerHTML=`<div class="route-day-checks"><strong>${dateLabel}</strong><label><input type="checkbox" data-day-flag="rain_full" ${d.rain_full?'checked':''} ${future||d.rain_mm!=null||busy?'disabled':''}>Choveu — considerar tudo regado</label><label><input type="checkbox" data-day-flag="no_water" ${d.no_water?'checked':''} ${future||d.has_watering||busy?'disabled':''}>Não reguei</label></div><p>${help} ${automaticHelp} ${!future?'Salvo ao marcar; desmarque para desfazer.':''}</p>${!future&&(d.rain_unknown||d.rain_mm!=null)?`<button class="button light" data-action="rain" data-date="${plan.date}">Editar chuva registrada</button>`:''}`;
 }
 el('route-day-status').onchange=async e=>{
  const input=e.target.closest('[data-day-flag]');if(!input||!plan||busy)return;
  const selectedDate=plan.date;busy=true;
  setControlsBusy(true);
  el('route-day-status').querySelectorAll('input').forEach(i=>i.disabled=true);
  el('route-error').textContent='Salvando a marcação do dia…';
  try{
   const result=await request('/api/route/day-status',{date:selectedDate,flag:input.dataset.dayFlag,enabled:input.checked});
   plan.day_status=result.day_status;if(typeof load==='function')await load();busy=false;await build();
  }catch(error){el('route-error').textContent=error.message}
  finally{busy=false;setControlsBusy(false);renderDayStatus()}
 };
 // Chaves distintas permitem uma rega confirmada e outra pendente na mesma posição.
 function displayedStops(){
  return [
   ...(plan.completed||[]).map((record,i)=>({key:`done-${record.record_id}`,point:record.point,record,radius:record.config.radius,label:`✓${i+1}`})),
   ...plan.points.map((point,i)=>({key:point.id,point,record:null,radius:plan.config.radius,label:`P${i+1}`}))
  ];
 }
 function renderStops(readOnly){
  return displayedStops().map(({key,point:pt,record,label,radius})=>`<article class="route-step${record?' completed':''}" data-step="${escape(key)}"${record?` data-record="${record.record_id}"`:''}>
   <button class="button light" data-highlight="${escape(key)}">${label} · ${escape(pt.id)}</button><strong>${nf(pt.minutes)} min</strong>
   <p>X ${nf(pt.x)} m · Y ${nf(pt.y)} m${record?` · Raio usado: ${nf(radius*100)} cm · ${nf(record.flow)} L/min · ${nf(record.flow*pt.minutes)} L estimados`:''}</p>
   ${record?`<span class="route-completed-label">✓ Rega realizada</span><button class="button light" data-undo-record="${record.record_id}">Desfazer confirmação</button>`:readOnly?`<small>${plan.assumed_completed?'Rega presumida':plan.historical?'Simulação do passado':plan.day_status?.no_water?'Dia sem rega manual':'Projeção futura'}</small>`:`<label>Minutos realizados<input type="number" min="0.1" max="720" step="0.1" value="${pt.minutes}" required data-minutes="${escape(pt.id)}"></label><button class="button primary" data-done="${escape(pt.id)}">Confirmar esta parada</button>`}
  </article>`).join('')+(!plan.points.length?'<p>Sem paradas pendentes para as metas atuais.</p>':'');
 }
 function render(){
  selectedPoint=null;selectedPlant=null;
  const p=plan,completed=p.completed||[],d=p.day_status||{},readOnly=p.forecast||p.historical||d.no_water,partialArea=p.mode==='nine';
  const excessReports=partialArea?p.reports.filter(r=>r.excess_l>0):[];
  renderDayStatus();
  el('route-result').innerHTML=`<div class="route-metrics"><span><b>${p.points.length}</b> paradas${p.assumed_completed?' presumidas':p.historical||d.no_water?' de referência':completed.length?' pendentes':''}</span>${completed.length?`<span><b>${completed.length}</b> realizadas</span>`:''}<span><b>${nf(p.minutes)}</b> min${completed.length?' restantes':''}</span><span><b>${nf(p.liters)}</b> L estimados${completed.length?' restantes':''}</span><span><b>${nf(100-p.unmet_percent)}%</b> ${partialArea?'da dose das plantas atendida':'da meta reposta'}</span><span><b>${nf(p.flow)}</b> L/min</span></div>
  ${partialArea?`<p class="route-mode-note"><strong>Até ${p.max_stops} paradas por dia</strong> · ${p.completed_stops} confirmadas · ${p.remaining_stops} disponíveis. ${p.assumed_completed?'Considerando este roteiro realizado, restam':'Se cumprir este roteiro, restarão'} ${nf(p.pending_l)} L da dose prevista. <a href="#route-plant-doses">Ver dose por planta ↓</a><br>A dose pode ser distribuída em parte do círculo. A cor de cada árvore compara os litros atribuídos com sua dose pendente; a aplicação no solo tem uma visualização separada.${excessReports.length?`<br><span class="route-dose-excess">${excessReports.length} planta(s) com água acima da dose pendente: ${nf(excessReports.reduce((sum,r)=>sum+r.excess_l,0))} L de sobra estimada no roteiro.</span>`:''}</p>`:''}
  <p class="route-status ${!d.rain_full&&(p.unmet_percent>3.1||p.empty_areas.length)?'partial':''}">${d.rain_full?'Chuva considerada rega completa, sem atribuir milímetros.':p.assumed_completed?'Roteiro considerado realizado ao encerrar o dia. Marque “Não reguei” se não aconteceu.':partialArea&&p.remaining_stops===0?`Limite de ${p.max_stops} paradas atingido neste dia. A pendência segue para os próximos dias.`:d.no_water?'Dia marcado sem rega manual. O roteiro abaixo é uma referência; o saldo pendente segue para os próximos dias.':p.unmet_percent>3.1||p.empty_areas.length?`Plano parcial: faltam ${nf(p.unmet_percent)}% ${partialArea?'da dose estimada das plantas':'da meta'}. ${p.historical?'Saldo reconstruído após os registros desse dia.':partialArea?'O saldo não atendido continua na projeção dos próximos dias.':'Consulte os percentuais no mapa e revise as áreas/metas antes de executar.'}`:'Roteiro dentro das metas do modelo.'} · ${p.historical?'Consulta do passado · simulação com mapa e metas atuais':p.forecast?'Projeção futura':'Hoje'} · Limite do aspersor: ${nf(p.config.radius*100)} cm.</p>
  <div class="route-layout"><section class="panel route-map-panel"><div class="route-map-heading"><h2>Pontos do dia</h2><button id="focus-route-map" class="button light">Expandir mapa</button></div>${partialArea?'<div id="route-map-layers" class="route-map-layers" role="group" aria-label="Visualização do mapa"><button type="button" data-layer="plants" aria-pressed="true">Dose por planta</button><button type="button" data-layer="soil" aria-pressed="false">Aplicação no solo</button></div>':''}<p class="route-legend-title" id="route-coverage-caption"></p><div class="route-legend" id="route-map-legend"></div><div id="route-dose-readout" class="route-dose-readout" aria-live="polite"></div><svg id="route-map" role="group" aria-label="Mapa interativo de árvores e paradas de aspersão" aria-describedby="route-coverage-caption route-dose-readout" viewBox="-0.6 -0.6 ${p.map.width+1.2} ${p.map.height+1.2}" style="width:100%;max-height:1000px"></svg><p id="route-point-detail" class="notice">Clique num ponto para localizar sua parada. X: da esquerda · Y: do fundo.</p></section>
  <section class="panel"><h2>${p.assumed_completed?'Roteiro presumido do dia':'Ordem das paradas'}</h2><p class="fine">${p.forecast?'Projeção das paradas para este dia.':p.assumed_completed?'Estas paradas são consideradas realizadas pela regra automática. Os pontos confirmados foram descontados antes, para não contar água duas vezes.':p.historical?'Simulação do que faltaria após os registros desse dia, usando o mapa e as metas atuais. Estes pontos não são regas realizadas.':d.no_water?'Você marcou que não regou. Desmarque a opção para confirmar uma parada, caso tenha regado.':'Confirmar pontos atualiza o saldo durante o dia. Ao encerrar o dia, o roteiro restante será considerado realizado, salvo marcação de “Não reguei” ou “Choveu”.'}</p>${completed.length?'<p class="route-completed-note">✓ Realizadas continuam na lista e no mapa. Os tempos do resumo e as cores de cobertura mostram apenas o roteiro restante.</p>':''}<div id="route-steps">${renderStops(readOnly)}</div></section></div>
  <details class="panel route-explanations"><summary>Limites, hipóteses e qualidade da cobertura</summary><p>Vazão ${p.flow_estimated?'padrão provisória':'informada'}: ${nf(p.flow)} L/min. Raio máximo: ${nf(p.config.radius)} m. Distribuição uniforme em toda a área do círculo, com aplicação zero fora do raio.</p>${partialArea?`<p>Modo experimental por planta: procura repor a dose pendente usando até ${p.max_stops} paradas por dia, contando também as já confirmadas. ${p.policy?.complete_dose_from && p.date<p.policy.complete_dose_from?'Este dia usa o cálculo anterior, que ativa árvores com saldo de 90% da dose.':'O roteiro prioriza completar a dose de cada árvore no mesmo dia. Com a dose concluída, o saldo volta a acumular pelo intervalo cadastrado.'} Uma dose incompleta continua pendente no dia seguinte.</p><p>Admite concentração local de até ${nf(p.concentration_limit)} vezes a referência uniforme. Sem sobreposição de raízes, isso permite atender uma dose completa em aproximadamente metade da área nominal. É uma hipótese de planejamento; raízes ativas e capacidade de retenção do solo não foram medidas. O espaço para nova água no mesmo trecho se recupera ao longo do intervalo configurado.</p><p>O indicador da planta compara a água atribuída antes de limitar o crédito com a dose pendente. Acima dessa dose há sobra no planejamento, sem afirmar que a planta está encharcada. Uma aplicação concentrada em parte da área não significa, por si só, excesso de dose.</p><p>Na área compartilhada, cada porção de água é repartida entre as plantas, proporcionalmente às referências de litros por área. A mesma água não é creditada integralmente a várias árvores. A dose e o percentual deste modo não são diretamente comparáveis à meta por trechos do modo original.</p>`:`<p>O cálculo limita a aplicação adicional ao déficit restante + ${nf((p.excess_allowance??.5)*100)}% da meta por trecho. É uma margem de planejamento escolhida, não um limite agronômico validado. As paradas confirmadas consomem esse orçamento; recalcular não libera água extra na mesma interseção.</p><p>Área que atinge a reposição: ${nf(p.area_satisfied_percent??0)}%. A porcentagem da meta reposta no resumo é ponderada pela quantidade, não pela área.</p>`}<p>Planejamento em ${nf(p.cell_size*100)} cm, conferência independente em ${nf((p.validation_cell_size??p.cell_size)*100)} cm. Pico deste roteiro: ${nf((p.peak_cycle_ratio??0)*100)}% da referência uniforme local.</p>${p.assumed_days?.length?`<p>O saldo inclui roteiros presumidos em ${p.assumed_days.length} dia(s) anterior(es): ${p.assumed_days.map(d=>new Date(d.date+'T12:00:00').toLocaleDateString('pt-BR')).join(', ')}. A reconstrução usa o mapa, as metas e o limite de pontos atuais.</p>`:''}${p.unknown_rain?'<p>Há chuva sem quantidade medida. Confira a umidade antes de executar.</p>':''}${p.forecast?'<p>Projeção: supõe os roteiros de hoje em diante cumpridos, exceto dias marcados sem rega, e nenhuma nova chuva.</p>':''}<p>${p.empty_areas.length?'Árvores sem área acessível amostrada: '+p.empty_areas.join(', '):''}</p></details>
  <section class="panel"><h2>Registros deste dia</h2>${p.assumed_completed?`<p>${p.points.length} parada(s) do roteiro acima consideradas realizadas automaticamente · ${nf(p.minutes)} min estimados. A hipótese pode ser desfeita marcando “Não reguei”.</p>`:''}${completed.map(r=>`<p>✓ ${escape(r.point.id)} · ${nf(r.point.minutes)} min · X ${nf(r.point.x)} / Y ${nf(r.point.y)} m · ${nf(r.flow)} L/min ${r.flow_estimated?'estimados':'informados'} <button class="button light" data-undo-record="${r.record_id}">Desfazer registro</button></p>`).join('')||'<p>Nenhuma parada confirmada.</p>'}${(p.manual_watering||[]).map(r=>`<p>✓ Rega manual · ${escape(r.plant_name)} · ${r.amount==null?'Ciclo confirmado, sem litros medidos':nf(r.amount)+' L'}${r.time_min?' · '+nf(r.time_min)+'–'+nf(r.time_max)+' min informados':''} <button class="button light" data-action="delete" data-id="${r.id}">Excluir registro</button></p>`).join('')}</section>
  <details class="panel" style="margin-top:18px"><summary>Áreas e metas provisórias por árvore · editar</summary><p class="fine">Área circular centrada na árvore, recortada pelas divisas e estruturas. Os valores vieram das referências do calendário. Palmeiras e espécies desconhecidas receberam hipóteses explícitas por porte. Tocos continuam como bananeiras; desmarque “Incluir” se desejar excluir uma área. ${partialArea?'Neste modo, a água de áreas sobrepostas é repartida entre as plantas; cada uma mantém seu saldo de litros.':'Áreas de árvores sobrepostas compartilham a água física; suas metas por trecho usam o maior déficit, sem duplicar a mesma água.'}</p><form id="route-targets"><fieldset ${p.historical?'disabled':''}><div style="overflow-x:auto"><table class="route-table"><thead><tr><th>Árvore</th><th>Incluir</th><th>Área nominal (m²)</th><th>Litros por ciclo</th><th>Intervalo (dias)</th></tr></thead><tbody>${p.targets.map(t=>`<tr data-tree="${escape(t.id)}"><td>${t.treeNo||''} · ${escape(t.species||t.name)}${t.condition==='toco'?' · toco':''}</td><td><input data-field="enabled" type="checkbox" ${t.enabled?'checked':''}></td><td><input aria-label="Área árvore ${t.treeNo}" data-field="area_m2" type="number" min="0.1" max="500" step="0.1" value="${t.area_m2}" required></td><td><input aria-label="Litros árvore ${t.treeNo}" data-field="volume_l" type="number" min="1" max="5000" step="1" value="${t.volume_l}" required></td><td><input aria-label="Intervalo árvore ${t.treeNo}" data-field="interval_days" type="number" min="1" max="60" step="0.1" value="${t.interval_days}" required></td></tr>`).join('')}</tbody></table></div><button class="button primary">Salvar metas e recalcular</button></fieldset>${p.historical?'<p class="fine">Metas atuais em consulta. Para editar, volte a Hoje.</p>':''}</form></details>
  <details id="route-plant-doses" class="panel" style="margin-top:18px" ${partialArea?'open':''}><summary>${partialArea?'Dose estimada e pendência por planta':'Conferir cobertura por árvore'}</summary><p class="fine">${partialArea?'Água atribuída é a parcela estimada para a planta, somando as paradas e repartindo as interseções. O crédito é limitado à dose pendente; uma sobra aparece separadamente, sem ser escondida por esse teto. Estes indicadores se referem às paradas ainda planejadas (presumidas em dias encerrados). As confirmadas já foram descontadas do saldo. Os indicadores não medem absorção ou encharcamento. Plantas fora do dia de rega também podem receber sobreposição.':'Percentual da área amostrada que recebe a reposição prevista. Litros em áreas compartilhadas aparecem em mais de uma linha: não some essas linhas como consumo total.'}</p><div style="overflow-x:auto"><table class="route-table"><thead><tr><th>Árvore</th><th>Prevista para este dia</th>${partialArea?'<th>Dose pendente</th><th>Água atribuída</th><th>Crédito no saldo</th><th>Saldo depois</th><th>Dose / situação</th><th>Área molhada</th>':'<th>Área acessível</th><th>Água nesta área</th><th>Meta espacial atendida</th>'}</tr></thead><tbody>${p.reports.map(r=>`<tr><td>${r.number||''} · ${escape(r.name)}</td><td>${r.due?'Sim':'Não; pode receber sobreposição'}</td>${partialArea?`<td>${nf(r.required_l)} L</td><td>${nf(r.applied_l)} L${r.excess_l>0?`<small class="route-dose-excess">${nf(r.excess_l)} L acima da dose</small>`:''}</td><td>${nf(r.credited_l)} L</td><td>${nf(r.remaining_l)} L</td><td><span class="route-dose-badge" style="--dose-color:${doseStyle(r).color}">${r.dose_percent==null?'—':nf(r.dose_percent)+'%'} · ${doseStyle(r).label}</span></td><td>${nf(r.wet_area_percent)}%</td>`:`<td>${nf(r.area)} m²</td><td>${nf(r.applied_l)} L</td><td>${nf(r.coverage)}%</td>`}</tr>`).join('')}</tbody></table></div></details>
  <p class="fine">Planejamento aproximado por células de ${nf(p.cell_size*100)} cm e posições candidatas em grade. Busca reduzir déficit e trocas de posição; não garante a solução matemática ótima. Metas, áreas e perfil ainda precisam de ajuste no quintal. A distribuição é uniforme dentro do círculo e zero além de ${nf(p.config.radius)} m. Rega manual histórica: os indivíduos identificados de goiabeira, limoeiro e abacateiro recebem crédito; a referência antiga de bananeira não é atribuída automaticamente às 13 plantas.</p>`;
  renderMapLegend();draw();bindCoverageReadout();fitRouteMap();
  if(partialArea)el('route-map-layers').onclick=e=>{const button=e.target.closest('[data-layer]');if(!button)return;mapLayer=button.dataset.layer;selectedPlant=null;renderMapLegend();draw(selectedPoint);bindCoverageReadout();fitRouteMap()};
  el('focus-route-map').onclick=()=>{const panel=el('route-map').closest('.route-map-panel');panel.classList.toggle('expanded');el('focus-route-map').textContent=panel.classList.contains('expanded')?'Voltar ao roteiro':'Expandir mapa';fitRouteMap()};
  el('route-targets').onsubmit=async e=>{e.preventDefault();const targets={};for(const tr of e.target.querySelectorAll('[data-tree]')){const t={};for(const input of tr.querySelectorAll('[data-field]'))t[input.dataset.field]=input.type==='checkbox'?input.checked:Number(input.value);targets[tr.dataset.tree]=t}try{await request('/api/route/targets',{targets});await build()}catch(error){el('route-error').textContent=error.message}};
 }
 function bindCoverageReadout(){
  const svg=el('route-map'),readout=el('route-dose-readout');
  const step=plan.validation_cell_size||.1;
  const key=(x,y)=>`${Math.floor(x/step)},${Math.floor(y/step)}`;
  const cells=new Map((plan.coverage_cells||[]).map(cell=>[key(cell.x,cell.y),cell]));
  const reset=restoreDoseReadout;
  const inspect=e=>{
   if(selectedPlant)return;
   const marker=e.target.closest('[data-plant]');
   if(marker){const report=plan.reports.find(r=>r.id===marker.dataset.plant);if(report)showPlant(report);return}
   if(!soilView())return;
   const matrix=svg.getScreenCTM();if(!matrix)return;
   const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());
   if(point.x<0||point.y<0||point.x>=plan.map.width||point.y>=plan.map.height){reset();return}
   const cell=cells.get(key(point.x,point.y));
   if(!cell){readout.textContent=plan.mode==='nine'?'Sem aplicação prevista neste trecho. A dose por planta está na tabela.':'Sem meta de reposição calculada neste trecho.';readout.style.removeProperty('--dose-color');return}
   const band=plan.mode==='nine'&&cell.over_limit?partialCoverageBands.at(-1):coverageBand(cell.ratio),percent=Math.round(cell.ratio*100);
   readout.style.setProperty('--dose-color',band.color);
   readout.textContent=plan.mode==='nine'?`${percent}% da referência uniforme · ${cell.over_limit?'acima do limite local experimental':'dentro do limite local experimental'}. Uso do limite, incluindo água anterior: ${nf(cell.limit_percent)}%.`:`${percent}% da meta neste trecho · ${percent<100?`Faltam ${100-percent}%`:percent>100?`${percent-100}% acima da meta`:'Meta atingida'}.`;
  };
  svg.onpointermove=inspect;
  svg.onpointerleave=e=>{if(e.pointerType!=='touch')reset()};
  svg.onclick=e=>{if(e.target.closest('[role="button"]'))return;selectedPlant=null;updatePlantSelection();reset();inspect(e)};
 }
 function fitRouteMap(){const panel=document.querySelector('#route-result .route-map-panel');if(!panel)return;if(innerWidth<=900||panel.classList.contains('expanded')){panel.style.removeProperty('--map-top');return}panel.style.setProperty('--map-top',Math.max(12,panel.getBoundingClientRect().top)+'px')}
 let mapFramePending=false;function scheduleMapFit(){if(mapFramePending)return;mapFramePending=true;requestAnimationFrame(()=>{mapFramePending=false;fitRouteMap()})}
 window.addEventListener('scroll',scheduleMapFit,{passive:true});window.addEventListener('resize',scheduleMapFit);
 function draw(selected){const svg=el('route-map');if(!svg)return;svg.replaceChildren();const ns='http://www.w3.org/2000/svg',n=(type,attrs,text)=>{const o=document.createElementNS(ns,type);for(const[k,v]of Object.entries(attrs))o.setAttribute(k,v);if(text)o.textContent=text;svg.append(o);return o};
 n('rect',{width:plan.map.width,height:plan.map.height,fill:'#fafbf3',stroke:'#6b8758','stroke-width':.04});
 const clip=n('clipPath',{id:'yard-route-clip'});const rect=document.createElementNS(ns,'rect');rect.setAttribute('width',plan.map.width);rect.setAttribute('height',plan.map.height);clip.append(rect);
 for(const t of plan.targets.filter(t=>t.enabled))n('circle',{'data-tree-area':t.id,cx:t.x,cy:t.y,r:Math.sqrt(t.area_m2/Math.PI),fill:'none',stroke:'#99b37d','stroke-width':.015,'pointer-events':'none','clip-path':'url(#yard-route-clip)'});
 if(soilView()&&plan.coverage_cells?.length){const step=plan.validation_cell_size||.1,canvas=document.createElement('canvas');canvas.width=Math.ceil(plan.map.width/step);canvas.height=Math.ceil(plan.map.height/step);const ctx=canvas.getContext('2d');for(const cell of plan.coverage_cells){ctx.fillStyle=(plan.mode==='nine'&&cell.over_limit?partialCoverageBands.at(-1):coverageBand(cell.ratio)).color;ctx.fillRect(Math.floor(cell.x/step),Math.floor(cell.y/step),1,1)}n('image',{x:0,y:0,width:canvas.width*step,height:canvas.height*step,href:canvas.toDataURL(),style:'image-rendering:pixelated','pointer-events':'none','clip-path':'url(#yard-route-clip)'})}
 for(const stop of displayedStops().filter(stop=>stop.key===selected))n('circle',{cx:stop.point.x,cy:stop.point.y,r:stop.radius,fill:'none',stroke:stop.record?'#527644':'#147aab','stroke-width':.035,'pointer-events':'none','clip-path':'url(#yard-route-clip)'});
 for(const t of plan.map.items){
  if(t.type==='rect')n('rect',{x:t.x-t.w/2,y:t.y-t.h/2,width:t.w,height:t.h,transform:`rotate(${t.rotation} ${t.x} ${t.y})`,fill:'#b9aa88'});
  if(t.type!=='circle')continue;
  const report=plan.mode==='nine'?plan.reports.find(r=>r.id===t.id):null;
  if(report){
   const color=soilView()?'#507c3d':doseStyle(report).color;
   const group=n('g',{'data-plant':t.id,tabindex:0,role:'button','aria-label':doseText(report),'aria-pressed':String(t.id===selectedPlant),style:'cursor:pointer;outline:none'});
   const ring=n('circle',{cx:t.x,cy:t.y,r:.22,fill:'#fffefa',stroke:color,'stroke-width':.095});group.append(ring);
   const label=n('text',{x:t.x,y:t.y+.07,'text-anchor':'middle','font-size':.21,'font-weight':700,fill:'#263b2f','pointer-events':'none'},String(t.treeNo||''));group.append(label);
   group.onclick=()=>selectPlant(report);group.onfocus=()=>{if(group.matches(':focus-visible'))selectPlant(report);else if(!selectedPlant)showPlant(report)};
   group.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();selectPlant(report)}};
  }else{n('circle',{cx:t.x,cy:t.y,r:.13,fill:'#507c3d'});n('text',{x:t.x,y:t.y+.28,'text-anchor':'middle','font-size':.19,fill:'#305927'},String(t.treeNo||''))}
 }
 for(const {key,point:pt,record,label} of displayedStops()){
  const dot=n('rect',{'data-stop':key,x:pt.x-.21,y:pt.y-.21,width:.42,height:.42,transform:`rotate(45 ${pt.x} ${pt.y})`,fill:key===selected?'#e18c32':record?'#527644':'#267da5',tabindex:0,role:'button','aria-label':`${record?'Rega realizada':'Parada pendente'} ${label}. ${pt.id}: ${nf(pt.minutes)} minutos`,style:'cursor:pointer;outline:none'});
  dot.onclick=()=>highlight(key,true);dot.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();highlight(key,true)}};
  n('text',{x:pt.x,y:pt.y+.065,'text-anchor':'middle','font-size':.16,fill:'white','pointer-events':'none'},label);
 }
  updatePlantSelection();
 }
 function highlight(id,revealCard=false){const stop=displayedStops().find(s=>s.key===id);if(!stop)return;selectedPlant=null;selectedPoint=id;restoreDoseReadout();draw(id);const pt=stop.point;el('route-point-detail').textContent=`${stop.record?'✓ Realizada · ':''}${pt.id}: ${nf(pt.minutes)} min · X ${nf(pt.x)} m da esquerda · Y ${nf(pt.y)} m do fundo. Raio${stop.record?' usado':''}: ${nf(stop.radius)} m.`;document.querySelectorAll('.route-step').forEach(r=>r.classList.toggle('chosen',r.dataset.step===id));if(revealCard){const panel=el('route-map').closest('.route-map-panel');panel.classList.remove('expanded');el('focus-route-map').textContent='Expandir mapa';fitRouteMap();const card=Array.from(el('route-steps').querySelectorAll('.route-step')).find(r=>r.dataset.step===id);if(card){card.querySelector('[data-highlight]')?.focus({preventScroll:true});card.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'nearest',inline:'nearest'})}}}
 el('route-result').onclick=async e=>{
  if(e.target.closest('a[href="#route-plant-doses"]')){e.preventDefault();el('route-plant-doses').open=true;el('route-plant-doses').scrollIntoView({behavior:'smooth',block:'start'});return}
  if(busy)return;
  const highlightButton=e.target.closest('[data-highlight]');if(highlightButton){highlight(highlightButton.dataset.highlight);return}
  const done=e.target.closest('[data-done]'),undo=e.target.closest('[data-undo-record]');if(!done&&!undo)return;
  const previousRecords=new Set((plan.completed||[]).map(r=>r.record_id));
  const undone=undo?(plan.completed||[]).find(r=>r.record_id===Number(undo.dataset.undoRecord)):null;
  const input=done?Array.from(el('route-steps').querySelectorAll('[data-minutes]')).find(i=>i.dataset.minutes===done.dataset.done):null;
  if(input&&!input.reportValidity())return;
  busy=true;setControlsBusy(true);renderDayStatus();
  el('route-result').querySelectorAll('[data-done],[data-undo-record]').forEach(b=>b.disabled=true);
  try{
   if(done)await request('/api/route/confirm',{run_id:plan.id,point_id:done.dataset.done,minutes:input.valueAsNumber});
   else await request('/api/route/undo',{id:Number(undo.dataset.undoRecord)});
   busy=false;await build();if(typeof load==='function')await load();
   const added=(plan?.completed||[]).find(r=>!previousRecords.has(r.record_id));
   const key=added?`done-${added.record_id}`:undone?.point.id;
   const card=Array.from(el('route-steps')?.querySelectorAll('.route-step')||[]).find(c=>c.dataset.step===key);
   if(card){highlight(key);card.scrollIntoView({behavior:'instant',block:'nearest'});card.querySelector(added?'[data-undo-record]':'[data-highlight]')?.focus({preventScroll:true})}
  }catch(error){el('route-error').textContent=error.message}
  finally{busy=false;setControlsBusy(false);renderDayStatus();el('route-result').querySelectorAll('[data-done],[data-undo-record]').forEach(b=>b.disabled=false)}
 };

 if(location.hash==='#roteiro')window.openSprinklerRoute();
})();
