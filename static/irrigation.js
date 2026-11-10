/* Modelo geométrico ilustrativo, sem dependências. */
function createIrrigation() {
  const defaults = () => ({radius:1.43,distribution:'uniform',flow:null,showHeat:true});
  function density(radius, minutes, config) {
    if(radius>config.radius||minutes<=0)return 0;
    return minutes/(Math.PI*config.radius**2);
  }
  function contains(x, y, item) {
    const a=-item.rotation*Math.PI/180,dx=x-item.x,dy=y-item.y;
    return Math.abs(dx*Math.cos(a)-dy*Math.sin(a))<=item.w/2 && Math.abs(dx*Math.sin(a)+dy*Math.cos(a))<=item.h/2;
  }
  function stations(state) {return state.items.filter(i=>i.type==='sprinkler'&&i.enabled&&i.minutes>0)}
  function at(x,y,points,config) {return points.reduce((sum,p)=>sum+density(Math.hypot(x-p.x,y-p.y),p.minutes,config),0)}
  function grid(state) {
    const config=state.irrigation,points=stations(state),structures=state.items.filter(i=>i.type==='rect');
    const step=Math.max(.06,Math.sqrt(state.width*state.height/75000));
    const cols=Math.ceil(state.width/step),rows=Math.ceil(state.height/step),dx=state.width/cols,dy=state.height/rows;
    const values=new Float32Array(cols*rows);let maximum=0,inside=0,structure=0,areaWet=0;
    for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
      const px=(x+.5)*dx,py=(y+.5)*dy,value=at(px,py,points,config);values[y*cols+x]=value;
      maximum=Math.max(maximum,value);inside+=value*dx*dy;
      if(value>0){areaWet+=dx*dy;if(structures.some(i=>contains(px,py,i)))structure+=value*dx*dy}
    }
    const total=points.reduce((sum,p)=>sum+p.minutes,0);
    // Integração espacial aproximada, normalizada analiticamente no disco completo.
    const outside=Math.max(0,total-inside);
    return {cols,rows,values,maximum,inside,structure,outside,areaWet,total};
  }
  return {defaults,density,contains,stations,at,grid};
}
if(typeof module!=='undefined'&&module.exports)module.exports=createIrrigation();
else window.Irrigation=createIrrigation();
