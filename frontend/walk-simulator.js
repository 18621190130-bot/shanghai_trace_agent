export function meters(a,b){const rad=Math.PI/180,dy=(b[1]-a[1])*rad,dx=(b[0]-a[0])*rad;return 12742000*Math.asin(Math.min(1,Math.sqrt(Math.sin(dy/2)**2+Math.cos(a[1]*rad)*Math.cos(b[1]*rad)*Math.sin(dx/2)**2)));}
export function samplePath(path,at){let remaining=Math.max(0,at);for(let i=1;i<path.length;i++){const d=meters(path[i-1],path[i]);if(remaining<=d){const f=d?remaining/d:0;return [path[i-1][0]+(path[i][0]-path[i-1][0])*f,path[i-1][1]+(path[i][1]-path[i-1][1])*f];}remaining-=d;}return path.at(-1)||null;}
export class WalkSimulator{
 constructor(onTick,canTick=()=>true){this.onTick=onTick;this.canTick=canTick;this.speed=1;this.kmh=4.5;this.at=0;this.elapsed=0;this.drift=0;this.accuracy=8;this.path=[];this.running=false;this.hold=false;this.generation=0;this.pending=false;}
 setPath(path,reset=true,routeVersion=null){
  this.generation++;this.pending=false;this.path=path;this.routeVersion=routeVersion;
  this.total=path.slice(1).reduce((n,p,i)=>n+meters(path[i],p),0);this.at=reset?0:Math.min(this.total,this.at);
 }
 step(dt){
  if(!this.path.length||this.pending||!this.canTick())return null;
  const from=this.at,beforeTime=this.elapsed,generation=this.generation,seconds=Math.min(dt,2)*this.speed;
  this.elapsed+=seconds;if(!this.hold)this.at=Math.min(this.total,this.at+this.kmh/3.6*seconds);
  const p=samplePath(this.path,this.at);if(!p)return null;
  const drift=this.drift*Math.sin(this.elapsed/11);
  const position={lng:p[0]+drift/(111320*Math.cos(p[1]*Math.PI/180)),lat:p[1],coordinate_system:'GCJ02'};
  const tick={location:position,accuracy:this.accuracy,mode:'simulation',elapsed:seconds};
  if(this.routeVersion)tick.simulation_step={route_version:this.routeVersion,from_m:from,to_m:this.at};
  const completed=()=>{if(this.generation!==generation)return;this.pending=false;if(this.at>=this.total)this.pause();};
  const failed=()=>{if(this.generation!==generation)return;this.pending=false;this.at=from;this.elapsed=beforeTime;this.pause();};
  try{
   const result=this.onTick(tick);
   if(result&&typeof result.then==='function'){this.pending=true;result.then(completed,failed);}
   else completed();
  }catch{failed();}
  return tick;
 }
 play(){if(this.running)return;this.running=true;this.timer=setInterval(()=>this.step(.5),500);}
 pause(){this.running=false;clearInterval(this.timer);}
 reset(){this.pause();this.generation++;this.pending=false;this.at=0;this.elapsed=0;}
}
