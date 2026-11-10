'use strict';
const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = n => new Intl.NumberFormat('pt-BR', {maximumFractionDigits:1}).format(n);
const dateObj = s => new Date(s + 'T12:00:00');
const dateText = (s, opts = {day:'2-digit',month:'short'}) => dateObj(s).toLocaleDateString('pt-BR', opts);
const iso = d => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
const icons = {1:'🌿',2:'🍈',3:'🍋',4:'🥑'};
let state, activeDate, submitModal, calendarStart = iso(new Date()), calendarDays = 28, loadSequence = 0;

async function api(path, payload) {
  const response = await fetch(path, payload === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Não foi possível salvar.');
  return data;
}
function toast(message) {
  $('#toast').textContent = message; $('#toast').hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => $('#toast').hidden = true, 4500);
}
function fail(error) { toast(error.message || 'Não foi possível completar a ação.'); }
function minuteText(liters) { return `${state.settings.flow_estimated?'≈ ':''}${fmt(liters/state.settings.effective_flow_lpm)} min${state.settings.flow_estimated?' estimados':' de mangueira'}`; }
function timeBadge(liters) { return `${state.settings.flow_estimated?'≈ ':''}${fmt(liters/state.settings.effective_flow_lpm)} min`; }
function recordedTime(e) {
  if(e.time_min) return e.time_min===e.time_max?`${fmt(e.time_min)} min informados`:`${fmt(e.time_min)}–${fmt(e.time_max)} min informados`;
  if(e.flow_lpm && e.amount!==null) return `${fmt(e.amount/e.flow_lpm)} min pela vazão registrada`;
  return 'tempo não informado';
}
function eventAmount(e) {
  if(e.basis==='rain_cycle_reference') return 'Chuva · ciclo reposto, sem mm';
  if(e.basis==='rain_observation') return 'Chuva sem medida';
  if(e.basis==='cycle_reference') return e.time_min ? `${fmt(e.time_min)}–${fmt(e.time_max)} min · litros desconhecidos` : 'Ciclo confirmado · litros desconhecidos';
  return `${fmt(e.amount)} ${e.kind==='rain'?'mm':'L'}`;
}
function goView() {
  const view = ['hoje','roteiro','calendario','mapa','plantas','historico','guia'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'hoje';
  document.body.classList.toggle('route-view',view==='roteiro');
  document.querySelectorAll('.view').forEach(el => el.hidden = el.id !== view);
  document.querySelectorAll('nav a').forEach(el => el.classList.toggle('active', el.dataset.view === view));
  if(view==='roteiro'&&window.openSprinklerRoute)window.openSprinklerRoute();
  if(view==='mapa'){const frame=$('#map-frame');if(!frame.getAttribute('src'))frame.src=frame.dataset.src;}
  $('#breadcrumb').textContent = {hoje:'VISÃO DE HOJE',calendario:'CALENDÁRIO',plantas:'MINHAS PLANTAS',historico:'HISTÓRICO',guia:'COMO CUIDAR',mapa:'MAPA E ASPERSOR',roteiro:'ROTEIRO DO ASPERSOR'}[view];
}
async function load() {
  const sequence = ++loadSequence;
  try {
    const data = await api(`/api/state?start=${calendarStart}&days=${calendarDays}`);
    if (sequence !== loadSequence) return;
    state = data;
    $('#connection-error').hidden = true;
    render();
  } catch(error) {
    $('#connection-error').hidden = false;
    $('#connection-error').textContent = 'Não foi possível carregar o calendário. Confira se o servidor está rodando. ' + error.message;
    throw error;
  }
}
function render() {
  $('#today-date').textContent = dateText(state.today,{weekday:'long',day:'numeric',month:'long',year:'numeric'}).toUpperCase();
  const due = state.current.items.filter(p => p.due);
  const hoseNote=state.settings.flow_estimated?`Tempos estimados com vazão padrão de ${fmt(state.settings.effective_flow_lpm)} L/min. Calibre a mangueira para ajustar.`:`Tempos calculados com vazão medida de ${fmt(state.settings.effective_flow_lpm)} L/min.`;
  $('#hose-note').innerHTML=`${hoseNote} <a href="#plantas">Ajustar mangueira →</a>`;
  $('#calendar-flow').textContent=hoseNote+' Dias sem rega prevista mostram 0 min. Tempos antigos informados ficam preservados.';
  const hasWater = state.events.some(e => e.kind === 'water');
  $('#setup-notice').innerHTML = !state.settings.calibrated ? `<div class="notice warning"><strong>Primeiro, ajuste o plano ao seu quintal.</strong>Volumes, áreas e intervalos são exemplos provisórios. ${hasWater ? '' : 'Ainda não há regas registradas: informe a data da última rega no botão “Registrar uma rega”.'} <a href="#plantas">Revisar parâmetros →</a></div>` : '';
  const references=state.events.filter(e=>e.basis==='cycle_reference').sort((a,b)=>b.date.localeCompare(a.date));
  $('#reference-notice').innerHTML = references.length ? `<div class="notice"><strong>Cálculo ancorado em regas confirmadas por você.</strong>Referência mais recente: ${dateText(references[0].date,{weekday:'long',day:'numeric',month:'long',year:'numeric'})}. A quantidade em litros é desconhecida. Para projetar, cada referência inicia um ciclo reposto; isso é uma hipótese de cálculo, não uma medição de umidade. <a href="#historico">Ver tempos e registros →</a></div>` : '';
  $('#hero-title').textContent = due.length ? `${due.length} ${due.length === 1 ? 'planta pede' : 'plantas pedem'} sua atenção hoje.` : 'Hoje, deixe a água descansar.';
  $('#hero-description').textContent = due.length ? 'O saldo calculado sugere conferir a rega. Observe a umidade do solo antes de seguir o plano.' : 'O saldo calculado ainda está reposto. Acompanhe a umidade e registre qualquer chuva que chegar.';
  const weekStart = dateObj(state.today); weekStart.setDate(weekStart.getDate()-6);
  const recent = state.events.filter(e => e.date >= iso(weekStart) && e.date <= state.today);
  const rain = recent.filter(e => e.kind === 'rain').reduce((a,e) => a+e.amount,0);
  const unknownRain=recent.filter(e=>e.kind==='rain'&&e.amount===null).length;
  const uncertain=state.current.items.some(i=>i.rain_uncertain);
  $('#rain-notice').innerHTML=uncertain?'<div class="notice warning"><strong>Choveu, mas a quantidade não foi medida.</strong>A chuva está no histórico. As próximas datas pedem conferência da umidade do solo; não calculamos um adiamento exato sem conhecer o volume. Se continuar úmido, evite uma nova rega só para cumprir a agenda.</div>':'';
  const water = recent.filter(e => e.kind === 'water' && e.amount!==null).reduce((a,e) => a+e.amount,0);
  const unknown=recent.filter(e=>e.kind==='water'&&e.basis==='cycle_reference').length;
  $('#stats').innerHTML = `<div class="stat"><span class="stat-icon">♧</span><div><strong>${due.length} de 4</strong><small>PARA CONFERIR HOJE</small></div></div><div class="stat"><span class="stat-icon">☂</span><div><strong>${unknownRain&&!rain?'—':fmt(rain)} <small style="display:inline">mm</small></strong><small>${unknownRain?'CHUVA SEM MM · 7 DIAS':'CHUVA REGISTRADA · 7 DIAS'}</small></div></div><div class="stat"><span class="stat-icon">♧</span><div><strong>${unknown&&!water?'—':fmt(water)} <small style="display:inline">L</small></strong><small>${unknown?`${unknown} REGAS SEM LITROS · 7 DIAS`:'REGADOS · ÚLTIMOS 7 DIAS'}</small></div></div>`;
  $('#plant-cards').innerHTML = state.plants.map(p => {
    const item = state.current.items.find(i => i.plant_id === p.id);
    const next = state.next_due[p.id];
    const last=state.events.filter(e=>e.kind==='water'&&e.plant_id===p.id).sort((a,b)=>b.date.localeCompare(a.date))[0];
    return `<article class="plant-card"><div class="plant-top"><span class="plant-art" aria-hidden="true">${icons[p.id]}</span><span class="status ${item.due?'due':''}">${item.due?'Conferir rega':item.watered_l||item.cycle_confirmed?'Rega registrada':'Sem rega prevista'}</span></div><h3>${esc(p.name)}</h3><p class="subtitle">${p.id===4?'Adulta · grande porte':'Adulta · no solo'}</p><div class="volume">${item.due?timeBadge(item.liters):'0 min'}<small>hoje</small></div><p class="plant-meta">Ciclo: ${minuteText(p.volume_l)} · ${fmt(p.volume_l)} L<br>${last?'Última rega: '+dateText(last.date)+'<br>':''}${item.due?'Sugestão para hoje':next?(item.rain_uncertain?'Conferir solo: ':'Próxima: ')+dateText(next):'Sem sugestão nos próximos 90 dias'}</p><button class="button ${item.due?'primary':'light'}" data-action="water" data-plant="${p.id}">Registrar rega</button></article>`;
  }).join('');
  const upcoming = state.upcoming.reduce((acc,day) => { const due=day.items.filter(i=>i.due); if(due.length) acc[day.date]=due.map(i=>state.plants.find(p=>p.id===i.plant_id)); return acc; },{});
  $('#upcoming').innerHTML = Object.keys(upcoming).sort().slice(0,3).map(day => `<div class="upcoming-row"><div class="date-tile">${dateText(day,{weekday:'short'})}<strong>${dateObj(day).getDate()}</strong></div><span>${upcoming[day].map(p=>esc(p.name)+' · '+timeBadge(p.volume_l)).join(', ')}</span><span class="total">${timeBadge(upcoming[day].reduce((s,p)=>s+p.volume_l,0))}</span></div>`).join('') || '<p class="form-help">Confirme as regas de hoje para acompanhar o próximo ciclo. O calendário mostra a simulação completa.</p>';
  $('#flow-summary').innerHTML = `<strong>Mangueira: ${fmt(state.settings.effective_flow_lpm)} L/min · ${state.settings.flow_estimated?'padrão estimado, ainda não medido':'vazão medida'}</strong>${hoseNote} Aproveitamento estimado da chuva: ${fmt(state.settings.rain_efficiency*100)}%.`;
  $('#plant-settings').innerHTML = state.plants.map(p => `<article class="plant-card"><div class="plant-top"><span class="plant-art">${icons[p.id]}</span><span class="status">Parâmetros editáveis</span></div><h3>${esc(p.name)}</h3><div class="settings-values"><div><strong>${fmt(p.volume_l)} L</strong><span>por ciclo</span></div><div><strong>${fmt(p.interval_days)} d</strong><span>sem chuva</span></div><div><strong>${fmt(p.area_m2)} m²</strong><span>área molhada</span></div></div><p><strong>Ciclo: ${minuteText(p.volume_l)}</strong></p><p>${esc(p.notes)}</p><p>Referência antiga: ${esc(p.original_time)}. Demanda do modelo: ${fmt(p.volume_l/p.interval_days)} L/dia.</p><button class="button light" data-action="edit" data-plant="${p.id}">Ajustar ${esc(p.name.toLowerCase())}</button></article>`).join('');
  $('#acknowledge').hidden = !!state.settings.calibrated;
  const events = [...state.events].sort((a,b)=> b.date.localeCompare(a.date) || b.id-a.id);
  $('#history-list').innerHTML = events.length ? events.map(e => `<div class="history-row"><span>${dateText(e.date,{day:'2-digit',month:'2-digit',year:'numeric'})}</span><div><strong>${e.kind==='rain'?'☂ Chuva':esc(state.plants.find(p=>p.id===e.plant_id)?.name || 'Planta')}</strong><small>${esc(e.notes)}${e.kind==='water'&&e.flow_lpm ? ` · vazão na data: ${fmt(e.flow_lpm)} L/min`:''}</small></div><span>${eventAmount(e)}</span><button class="delete" data-action="delete" data-id="${e.id}">Excluir</button></div>`).join('') : '<div class="empty">Seu histórico começa na primeira rega ou chuva registrada.<br><button class="button light" data-action="water">Registrar a última rega</button></div>';
  $('#sprinkler-history').innerHTML='<h3>Paradas do aspersor realizadas</h3>'+(state.sprinkler_records||[]).map(r=>`<div class="history-row"><span>${dateText(r.date)}</span><div><strong>${esc(r.point.id)}</strong><small>X ${fmt(r.point.x)} / Y ${fmt(r.point.y)} m · ${fmt(r.flow)} L/min ${r.flow_estimated?'estimados':'informados'}</small></div><span>${fmt(r.point.minutes)} min</span></div>`).join('')+((state.sprinkler_records||[]).length?'':'<p class="fine">Nenhuma parada confirmada. Confirme as etapas realizadas no roteiro.</p>');
  renderCalendar(); goView();
}
function renderCalendar() {
  $('#calendar-start').value = calendarStart;
  $('#calendar-days').value = String(calendarDays);
  if (!state.calendar.some(d=>d.date===activeDate)) activeDate = state.calendar[0]?.date;
  $('#calendar').innerHTML = state.calendar.map(day => {
    const future = day.date >= state.today;
    const due = future&&!day.no_water ? day.items.filter(p=>p.due) : [];
    const waters = day.events.filter(e=>e.kind==='water');
    return `<button class="day ${day.date===state.today?'is-today':''} ${day.date===activeDate?'selected':''}" data-day="${day.date}" aria-label="${esc(dateText(day.date,{weekday:'long',day:'numeric',month:'long'}))}"><span class="day-label">${dateText(day.date,{weekday:'short'})}<span>${dateText(day.date,{month:'short'})}</span></span><span class="day-number">${dateObj(day.date).getDate()}</span>${day.no_water?'<span class="calendar-chip">Não reguei</span>':''}${day.rain_full?'<span class="calendar-chip rain">☂ Ciclo reposto · sem mm</span>':''}${day.rain_unknown?'<span class="calendar-chip rain">☂ Sem medida</span>':''}${day.rain_mm?`<span class="calendar-chip rain">☂ ${fmt(day.rain_mm)} mm</span>`:''}${waters.map(e=>`<span class="calendar-chip">✓ ${esc(state.plants.find(p=>p.id===e.plant_id).name)} · ${recordedTime(e)}</span>`).join('')}${due.map(i=>`<span class="calendar-chip">${i.rain_uncertain?'? ':''}${esc(i.name)} · ${timeBadge(i.liters)}</span>`).join('')}${!due.length&&!waters.length&&!day.rain_mm&&!day.rain_unknown&&!day.rain_full&&!day.no_water?`<span class="rest">${future?'0 min · sem rega':'Sem registro'}</span>`:''}</button>`;
  }).join('');
  renderDay();
}
function renderDay() {
  const day = state.calendar.find(d=>d.date===activeDate);
  if (!day) return;
  const future = day.date > state.today, past = day.date < state.today;
  const rows=day.items.map(i=>{
    const plant=state.plants.find(p=>p.id===i.plant_id);
    const actual=day.events.filter(e=>e.kind==='water'&&e.plant_id===i.plant_id);
    const recorded=actual.length ? actual.map(e=>recordedTime(e)+' · '+eventAmount(e)).join('; ') : '';
    let headline;
    if(day.no_water) headline='Dia marcado sem rega manual.';
    else if(past) headline=recorded?'Realizado: '+recorded:'Sem registro de rega neste dia.';
    else headline=i.due?`Tempo previsto: ${minuteText(i.liters)} · ${fmt(i.liters)} L`:'0 min previstos neste dia · sem rega adicional sugerida.';
    return `<div class="detail-row"><div><strong>${esc(i.name)} — ${headline}</strong><small>${!past&&recorded?'Já registrado: '+recorded+'. ':''}${i.rain_uncertain?'Chuva sem mm: conferir o solo antes de seguir o tempo previsto. ':''}Referência atual por ciclo: ${minuteText(plant.volume_l)} (${fmt(plant.volume_l)} L). ${day.rain_mm?`Crédito estimado da chuva: até ${fmt(i.rain_credit_l)} L.`:''}</small></div>${!future?`<button class="button light" data-action="water" data-plant="${i.plant_id}" data-date="${day.date}">Registrar</button>`:''}</div>`;
  }).join('');
  $('#day-detail').innerHTML=`<h3>${dateText(day.date,{weekday:'long',day:'numeric',month:'long',year:'numeric'})}</h3><p class="fine">${future?'Projeção, considerando as sugestões anteriores realizadas e sem chuva futura.':past?'Histórico real. Os tempos informados na época são preservados.':'Confira o solo antes de seguir os tempos previstos.'} ${day.rain_full?'Chuva considerada rega completa, sem mm medidos.':''} ${day.no_water?'Você marcou que não regou manualmente.':''} ${day.rain_unknown?'Chuva registrada sem medida.':''} ${day.rain_mm?`Chuva registrada: ${fmt(day.rain_mm)} mm.`:''}</p>${rows}${!future?`<button class="button light" style="margin-top:14px" data-action="rain" data-date="${day.date}">Registrar chuva deste dia</button>`:''}`;
}
function modal(title, fields, handler, saveLabel='Salvar registro') {
  $('#modal-title').textContent=title; $('#modal-fields').innerHTML=fields;
  $('#form-error').textContent=''; $('#save-button').textContent=saveLabel;
  submitModal=handler; $('#modal').showModal();
}
function input(name) { return $('#modal-form').elements.namedItem(name); }
function waterModal(pid=1, day=state.today) {
  modal('Registrar rega', `<p class="form-help">Informe a data real. Se não souber quantos litros aplicou, escolha “Ciclo sem volume”: a data vira referência para o próximo ciclo, sem inventar litros.</p><label>Planta<select name="plant_id">${state.plants.map(p=>`<option value="${p.id}" ${p.id===pid?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label><label>Data<input type="date" name="date" value="${day}" min="2000-01-01" max="${state.today}" required></label><label>Como registrar<select name="unit"><option value="liters">Litros</option>${state.settings.flow_lpm?'<option value="minutes">Minutos com vazão medida</option>':''}<option value="cycle">Ciclo sem volume conhecido</option></select></label><label>Quantidade<input name="amount" type="number" min="0.01" max="10000" step="0.01" required></label><div id="cycle-fields" hidden><div class="form-cols"><label>Tempo mínimo (min, opcional)<input name="time_min" type="number" min="0.01" max="1440" step="0.01"></label><label>Tempo máximo (min, opcional)<input name="time_max" type="number" min="0.01" max="1440" step="0.01"></label></div></div><div class="form-result" id="water-result"></div><label>Observação (opcional)<textarea name="notes" maxlength="1000" placeholder="Ex.: rotina concluída, volume não medido"></textarea></label>`, async () => {
    if(input('unit').value==='cycle') {
      const low=input('time_min').value, high=input('time_max').value;
      if(Boolean(low)!==Boolean(high)) throw new Error('Preencha os dois tempos ou deixe ambos vazios.');
      await api('/api/events',{kind:'water',basis:'cycle_reference',date:input('date').value,plant_id:Number(input('plant_id').value),time_min:low?Number(low):null,time_max:high?Number(high):null,notes:input('notes').value});
      return;
    }
    const amount = Number(input('amount').value) * (input('unit').value==='minutes'?state.settings.flow_lpm:1);
    await api('/api/events',{kind:'water', date:input('date').value, plant_id:Number(input('plant_id').value), amount, notes:input('notes').value});
  });
  const update = () => {
    const cycle=input('unit').value==='cycle';
    input('amount').disabled=cycle; input('amount').required=!cycle; $('#cycle-fields').hidden=!cycle;
    if(cycle) { $('#water-result').textContent='Hipótese para o calendário: o ciclo foi reposto nessa data. Litros permanecem desconhecidos. Use apenas se considera a rega concluída, não para uma rega parcial.'; return; }
    const liters=Number(input('amount').value)*(input('unit').value==='minutes'?state.settings.flow_lpm:1);
    $('#water-result').textContent=`${fmt(liters)} L aplicados${state.settings.flow_lpm?' · '+minuteText(liters):' · vazão ainda não medida'}`;
  };
  const pickUnit=()=>{input('amount').value='';update();};
  input('plant_id').onchange=pickUnit;
  input('unit').onchange=pickUnit;
  input('amount').oninput=update; update();
}
function rainModal(day=state.today) {
  const existing = date => state.events.find(e=>e.kind==='rain'&&e.date===date);
  modal('A chuva também cuida.', `<p class="form-help">Não sabe os milímetros? Registre que choveu, sem adivinhar um número. Para chuva na madrugada, use a data em que ela ocorreu após a meia-noite e anote o período.</p><label>Data<input name="date" type="date" value="${day}" min="2000-01-01" max="${state.today}" required></label><label>Você mediu a chuva?<select name="rain_mode"><option value="full">Choveu — considerar tudo regado, sem mm</option><option value="unknown">Só registrar chuva, sem repor o ciclo</option><option value="measured">Tenho a quantidade em mm</option></select></label><label>Chuva total do dia (mm)<input name="amount" type="number" min="0.01" max="500" step="0.1" placeholder="Leitura do pluviômetro"></label><label>Observação (opcional)<textarea name="notes" maxlength="1000" placeholder="Ex.: madrugada de sexta para sábado; sem pluviômetro"></textarea></label><div id="rain-result" class="form-result"></div><p class="form-help">Salvar novamente na mesma data substitui o registro anterior. Se a chuva atravessou a meia-noite e você não mediu os dois dias separadamente, mantenha uma única observação e descreva o período.</p>`, async () => {
    const mode=input('rain_mode').value;
    await api('/api/events',{kind:'rain',basis:mode==='full'?'rain_cycle_reference':mode==='unknown'?'rain_observation':'quantity',date:input('date').value,amount:mode==='measured'?Number(input('amount').value):null,notes:input('notes').value});
  });
  const update=()=>{const full=input('rain_mode').value==='full',unknown=input('rain_mode').value!=='measured';input('amount').disabled=unknown;input('amount').required=!unknown;$('#rain-result').textContent=full?'Considera o ciclo de todas as árvores reposto e recalcula as próximas datas, sem atribuir milímetros. Use quando a chuva tiver molhado bem o solo.':unknown?'A chuva será marcada no calendário. As próximas regas pedirão conferência do solo; sem mm, não há como calcular um adiamento exato.':'O total informado será usado para recalcular o saldo e as próximas datas das quatro plantas.';};
  const pickDate=()=>{const e=existing(input('date').value);input('rain_mode').value=e?.basis==='rain_observation'?'unknown':e&&e.amount!==null?'measured':'full';input('amount').value=e?.amount||'';input('notes').value=e?.notes||'';update();};
  input('rain_mode').onchange=update; input('date').onchange=pickDate; pickDate();
}
function flowModal() {
  modal('Conheça sua mangueira', `<p class="form-help">Você pode usar o padrão provisório de ${fmt(state.settings.default_flow_lpm)} L/min para visualizar os tempos. Para ajustar, encha um balde usando o mesmo bico e abertura da rega e cronometre.</p><label>Vazão usada no calendário<select name="source"><option value="default">Padrão estimado · ${fmt(state.settings.default_flow_lpm)} L/min</option><option value="measured">Minha vazão medida</option></select></label><div class="form-cols"><label>Volume do balde (L)<input name="bucket" type="number" min="0.1" max="100" step="0.1" value="10"></label><label>Tempo para encher (s)<input name="seconds" type="number" min="1" max="3600" step="0.1" placeholder="Ex.: 60"></label></div><label>Vazão medida (L/min)<input name="flow" type="number" min="0.01" max="200" step="0.01" value="${state.settings.flow_lpm||''}" placeholder="Calculada pelo teste, ou digite se já mediu"></label><div id="flow-result" class="form-result"></div><label>Aproveitamento estimado da chuva (%)<input name="efficiency" type="number" min="0" max="100" step="1" value="${state.settings.rain_efficiency*100}" required></label><p class="form-help">Alterar a vazão muda os minutos previstos. As datas, os litros do plano e os tempos antigos registrados permanecem preservados.</p>`, async () => {
    await api('/api/settings',{flow_lpm:input('source').value==='default'?null:Number(input('flow').value),rain_efficiency:Number(input('efficiency').value)/100});
  },'Salvar mangueira');
  const preview=()=>{
    const estimated=input('source').value==='default';
    input('flow').disabled=estimated; input('flow').required=!estimated;
    const flow=estimated?state.settings.default_flow_lpm:Number(input('flow').value);
    $('#flow-result').textContent=flow>0?`${estimated?'Estimativa padrão':'Vazão medida'}: ${fmt(flow)} L/min. 100 L levam aproximadamente ${fmt(100/flow)} minutos.`:'Informe a vazão ou faça a medição com o balde.';
  };
  const calculate=()=>{const seconds=Number(input('seconds').value),bucket=Number(input('bucket').value);if(seconds>0&&bucket>0){input('source').value='measured';input('flow').value=(bucket*60/seconds).toFixed(2);}preview();};
  input('source').value=state.settings.flow_estimated?'default':'measured';
  input('source').onchange=preview;input('bucket').oninput=calculate;input('seconds').oninput=calculate;input('flow').oninput=preview;preview();
}
function editModal(pid) {
  const p=state.plants.find(p=>p.id===pid);
  modal(`Ajustar ${p.name.toLowerCase()}`, `<p class="form-help">Defina com base na área das raízes que recebe água e na umidade observada. Solo variável: confira mais de um ponto.</p><label>Volume por ciclo (L)<input name="volume" type="number" min="1" max="5000" step="0.1" value="${p.volume_l}" required></label><label>Intervalo de referência sem chuva (dias)<input name="interval" type="number" min="1" max="60" step="0.1" value="${p.interval_days}" required></label><label>Área efetivamente molhada pela chuva (m²)<input name="area" type="number" min="0.1" max="500" step="0.1" value="${p.area_m2}" required></label><p class="form-help">Uma área circular tem π × raio². A área inicial é um exemplo; meça a área útil ao redor da planta. Frações de dia são acumuladas no saldo, com regas sugeridas em dias inteiros.</p><label>Notas de manejo<textarea name="notes" maxlength="1000">${esc(p.notes)}</textarea></label><p class="form-help">Alterar os parâmetros recalcula o modelo inteiro. Os litros já registrados não mudam.</p>`, async () => {
    await api('/api/plants',{id:pid,volume_l:Number(input('volume').value),interval_days:Number(input('interval').value),area_m2:Number(input('area').value),notes:input('notes').value});
  },'Salvar parâmetros');
}
document.addEventListener('click', event => {
  const button = event.target.closest('[data-action]');
  if (!button || !state) return;
  const action = button.dataset.action;
  if(action==='water') waterModal(Number(button.dataset.plant||1),button.dataset.date||state.today);
  if(action==='rain') rainModal(button.dataset.date||state.today);
  if(action==='flow') flowModal();
  if(action==='edit') editModal(Number(button.dataset.plant));
  if(action==='delete') {
    const e=state.events.find(e=>e.id===Number(button.dataset.id));
    modal('Excluir este registro?',`<p>Excluir ${e.kind==='rain'?'chuva':'rega'} de ${dateText(e.date)} (${eventAmount(e)})?</p><p class="form-help">O calendário será recalculado sem este registro.</p>`, async()=>api('/api/events/delete',{id:e.id}),'Excluir registro');
  }
});
document.querySelectorAll('.close').forEach(el=>el.onclick=()=>$('#modal').close());
$('#modal-form').addEventListener('submit',async event=>{
  event.preventDefault(); $('#form-error').textContent=''; $('#save-button').disabled=true;
  try { await submitModal(); $('#modal').close(); await load(); window.invalidateSprinklerRoute?.(); toast('Salvo. O calendário foi recalculado.'); }
  catch(error){ if($('#modal').open) $('#form-error').textContent=error.message; else fail(error); }
  finally { $('#save-button').disabled=false; }
});
$('#calendar').onclick=event=>{const day=event.target.closest('[data-day]'); if(day){activeDate=day.dataset.day;renderCalendar();}};
async function calendarChange() { activeDate=null; await load(); }
$('#calendar-start').onchange=()=>{ if(!$('#calendar-start').value)return; calendarStart=$('#calendar-start').value; calendarChange().catch(fail); };
$('#calendar-days').onchange=()=>{calendarDays=Number($('#calendar-days').value);calendarChange().catch(fail);};
for(const [id,sign] of [['prev',-1],['next',1]]) $('#'+id).onclick=()=>{const d=dateObj(calendarStart);d.setDate(d.getDate()+sign*calendarDays);calendarStart=iso(d);calendarChange().catch(fail);};
$('#go-today').onclick=()=>{calendarStart=state.today;calendarChange().catch(fail);};
$('#acknowledge').onclick=async()=>{try {await api('/api/calibrated',{});await load();toast('Parâmetros marcados como revisados. Continue observando o solo.');}catch(error){fail(error);}};
window.addEventListener('hashchange',goView);
goView(); load().catch(fail);

// O mapa acompanha o conteúdo: a rolagem pertence somente à página principal.
const mapFrame = document.getElementById('map-frame');
let mapSizeObserver;
function fitMapFrame() {
  const body = mapFrame.contentDocument?.body;
  if (!body || !mapFrame.getBoundingClientRect().width) return;
  const height = Math.ceil(body.getBoundingClientRect().height) + 2;
  if (height > 2 && mapFrame.style.height !== height + 'px') mapFrame.style.height = height + 'px';
}
mapFrame.addEventListener('load', () => {
  mapSizeObserver?.disconnect();
  const body = mapFrame.contentDocument?.body;
  if (!body) return;
  body.classList.add('embedded');
  mapSizeObserver = new ResizeObserver(fitMapFrame);
  mapSizeObserver.observe(body);
  fitMapFrame();
});
window.addEventListener('resize', fitMapFrame);
window.addEventListener('hashchange', () => requestAnimationFrame(fitMapFrame));
