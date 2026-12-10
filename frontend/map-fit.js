import {project,unproject} from './lib.js';

export function routeFitPoints(stops,catalogue,legs,extraLegs=[]){
 const points=stops.flatMap(s=>{const c=s.estimated_coordinates||catalogue.find(p=>p.id===s.poi_id)?.coordinates;return c?[[c[1],c[0]]]:[];});
 for(const leg of [...legs,...extraLegs]){
  if(leg.polyline?.length)points.push(...leg.polyline);
  else for(const endpoint of [leg.origin,leg.destination])if(endpoint)points.push([endpoint.lng,endpoint.lat]);
 }
 return points.filter(p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1]));
}

export function fitRouteViewport(points,width,height,{minZoom=10,maxZoom=17,fraction=.72}={}){
 points=points.filter(p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1]));
 if(!points.length)return null;
 let result;
 for(let z=maxZoom;z>=minZoom;z--){
  const xy=points.map(p=>project(...p,z));
  const left=Math.min(...xy.map(p=>p[0])),right=Math.max(...xy.map(p=>p[0])),top=Math.min(...xy.map(p=>p[1])),bottom=Math.max(...xy.map(p=>p[1]));
  result={center:unproject((left+right)/2,(top+bottom)/2,z),zoom:z};
  if(right-left<=width*fraction&&bottom-top<=height*fraction)break;
 }
 return result;
}
