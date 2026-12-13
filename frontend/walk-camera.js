import {meters,samplePath} from './walk-simulator.js';
import {project,unproject} from './lib.js';

// Use committed progress at crossings. A detour has its own geometry and mileage.
function nearestOffset(path,point){
 const scale=Math.cos(point[1]*Math.PI/180);
 let best=Infinity,offset=0,total=0;
 for(let i=1;i<path.length;i++){
  const a=path[i-1],b=path[i],dx=(b[0]-a[0])*scale,dy=b[1]-a[1];
  const x=(point[0]-a[0])*scale,y=point[1]-a[1],length=meters(a,b);
  if(!length)continue;
  const t=Math.max(0,Math.min(1,(dx*x+dy*y)/(dx*dx+dy*dy)));
  const gap=Math.hypot(x-t*dx,y-t*dy);
  if(gap<best){best=gap;offset=total+t*length;}
  total+=length;
 }
 return offset;
}

export function routeBearing(path,point,projection){
 if(path.length<2)return null;
 const at=Number.isFinite(projection?.along)&&projection.gap<=60?projection.along:nearestOffset(path,point);
 const here=samplePath(path,at);
 if(!here||meters(here,point)>60)return null;
 // Look a few strides ahead so small bends don't continually spin the map.
 const ahead=samplePath(path,at+12);
 const from=meters(here,ahead)<1?samplePath(path,at-8):here;
 if(meters(from,ahead)<1)return null;
 const east=(ahead[0]-from[0])*Math.cos(point[1]*Math.PI/180);
 return (Math.atan2(east,ahead[1]-from[1])*180/Math.PI+360)%360;
}

export function forwardCenter(point,bearing,height,zoom){
 if(!Number.isFinite(bearing))return point;
 const angle=bearing*Math.PI/180,lead=height*.20;
 const [x,y]=project(...point,zoom);
 return unproject(x+lead*Math.sin(angle),y-lead*Math.cos(angle),zoom);
}

export function rotateOffset(x,y,degrees){
 const a=degrees*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
 return [x*c-y*s,x*s+y*c];
}
