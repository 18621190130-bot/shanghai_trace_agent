// Each layer owns its overlays. Replacing a detour cannot touch the main route.
export class MapLayers {
 constructor(map){this.map=map;this.layers=new Map();this.signatures=new Map();}
 replace(name,signature,create){if(this.signatures.get(name)===signature)return false;this.clear(name);const objects=create();this.layers.set(name,objects);this.signatures.set(name,signature);if(objects.length)this.map.add(objects);return true;}
 clear(name){const objects=this.layers.get(name);if(objects?.length)this.map.remove(objects);this.layers.delete(name);this.signatures.delete(name);}
 objects(name){return this.layers.get(name)||[];}
 destroy(){for(const name of [...this.layers.keys()])this.clear(name);}
}
export const routeStyle={strokeColor:'#C9AAD6',strokeWeight:8,isOutline:false,outlineColor:'#22222A',borderWeight:2,showDir:true,lineCap:'round',lineJoin:'round',zIndex:45};
export const auxiliaryStyle=kind=>({...routeStyle,strokeColor:kind==='start_access'?'#79BFE8':'#83D5BC',strokeWeight:kind==='start_access'?8:6,strokeStyle:kind==='start_access'?'solid':'dashed',showDir:kind==='start_access',zIndex:48});

// Sample by projected distance, independent of how densely the provider encoded bends.
export function routeChevrons(points,spacing=46){
 const arrows=[];
 let remaining=spacing/2;
 for(let i=1;i<points.length;i++){
  const [x,y]=points[i-1],dx=points[i][0]-x,dy=points[i][1]-y;
  const length=Math.hypot(dx,dy);
  if(!Number.isFinite(length)||!length)continue;
  const u=dx/length,v=dy/length;
  while(remaining<=length){
   const a=x+remaining*u,b=y+remaining*v;
   arrows.push([[a-1.6*u+2.5*v,b-1.6*v-2.5*u],[a+1.6*u,b+1.6*v],
                [a-1.6*u-2.5*v,b-1.6*v+2.5*u]]);
   remaining+=spacing;
  }
  remaining-=length;
 }
 return arrows;
}
