const assert = require('node:assert/strict');
const model = require('../static/irrigation.js');
const config = model.defaults();
for (const minutes of [0, 1, 20, 120, 1440]) {
  for (const redistribute of [false, true]) {
    const c = {...config, redistribute};
    const dr=c.radius/10000;
    let integral = 0;
    for(let j=0;j<10000;j++){const r=(j+.5)*dr;integral+=model.density(r,minutes,c)*2*Math.PI*r*dr;}
    assert.ok(Math.abs(integral-minutes) < Math.max(.001,minutes*.0001), 'Conserva o volume uniforme');
  }
}
assert.equal(model.density(1.44, 30, config), 0, 'Não aumenta o raio');
const ratio = t => model.density(.3,t,config)/model.density(.7,t,config);
assert.equal(ratio(1),1,'Uniforme em qualquer distância');
assert.equal(ratio(120),1,'Continua uniforme com o tempo');
for(const r of [0,.21,.4,.7,1.07,1.43])assert.equal(model.density(r,20,config),20/(Math.PI*1.43**2));
for(const radius of [.1,.3,.7,1.2])assert.ok(model.density(radius,120,config)>model.density(radius,20,config), 'Todas as faixas acumulam mais água com o tempo');
const station = {type:'sprinkler',x:5,y:5,w:.22,h:.22,rotation:0,minutes:20,enabled:true};
const sample={width:10,height:10,irrigation:config,items:[station]};
const g=model.grid(sample);
assert.ok(Math.abs(g.inside-20)<.3,'Integração espacial aproxima o total dentro do terreno');
sample.items.push({...station});
assert.ok(Math.abs(model.at(5.3,5,model.stations(sample),config)-2*model.density(.3,20,config))<1e-8,'Etapas sobrepostas somam');
sample.items=[{...station,x:0,y:0}];
const corner=model.grid(sample);
assert.ok(corner.outside/corner.total>.73&&corner.outside/corner.total<.77,'Aspersor no canto aplica aproximadamente 75% fora do terreno');
console.log('Modelo de aspersão: conservação, sobreposição, tempo, alcance e recorte verificados.');

assert.equal(model.density(1.430001,120,config),0);
for (const radius of [.1, 1.875, 2, 20]) {
  const changed = {...config, radius};
  assert.equal(model.density(radius, 20, changed), 20 / (Math.PI * radius ** 2));
  assert.equal(model.density(radius + .000001, 20, changed), 0, 'Respeita o raio escolhido');
}
assert.equal(model.density(0, 20, {...config, radius: 2}), model.density(0, 20, {...config, radius: 1}) / 4, 'Dobrar o raio distribui a vazão por uma área quatro vezes maior');
for(const edge of [.21,.4,1.07])assert.ok(Math.abs(model.density(edge-1e-5,20,config)-model.density(edge+1e-5,20,config))<.01,'Transições contínuas');
