import test from 'node:test';
import assert from 'node:assert/strict';
import {MapLayers,routeChevrons} from '../map-layers.js';
import {SDKMapController} from '../amap-sdk.js';
import {MapController} from '../map-controller.js';

test('arrows follow the next bend and ignore repeated points',()=>{
 const arrows=routeChevrons([[110,0],[110,0],[100,0],[70,0],[70,50]]);
 assert.equal(arrows.length,2);
 const [west,south]=arrows;
 assert.ok(west[1][0]<west[0][0]&&west[1][0]<west[2][0]);
 assert.ok(south[1][1]>south[0][1]&&south[1][1]>south[2][1]);
 assert.equal(south[1][0],70);
});

test('mobile directions stay on the live leg, reuse overlays and resample at zoom end',()=>{
 let zoom=17;
 const map={getZoom:()=>zoom,add(){},remove(){}};
 const layers=new MapLayers(map);
 const leg={status:'AVAILABLE',polyline:[[121.46,31.21],[121.45,31.21]]};
 const controller={ready:true,map,layers,legs:[leg],customDirections:true,AMap:{Polyline:class{constructor(o){Object.assign(this,o);}}}};
 const draw=()=>SDKMapController.prototype.drawDirections.call(controller);
 draw();
 const arrows=layers.objects('directions');
 assert.ok(arrows.length>0&&arrows.every(a=>a.strokeColor==='#fff'&&a.path[1][0]<a.path[0][0]));
 draw();assert.equal(layers.objects('directions'),arrows);
 zoom++;draw();assert.ok(layers.objects('directions').length>arrows.length);
 leg.status='FALLBACK_ESTIMATE';draw();assert.equal(layers.objects('directions').length,0);
});

test('fallback draws white strokes only for verified geometry',()=>{
 const leg={status:'AVAILABLE',polyline:[[0,0],[100,0]],origin:{lng:0,lat:0},destination:{lng:100,lat:0}};
 const view={width:390,height:500,nearby:[],lines:{setAttribute(){}},legs:[leg],pos:p=>p,points:()=>[],markerLayer:{querySelectorAll:()=>[]}};
 MapController.prototype.draw.call(view);
 assert.match(view.lines.innerHTML,/stroke="white"/);
 leg.status='FALLBACK_ESTIMATE';
 MapController.prototype.draw.call(view);
 assert.doesNotMatch(view.lines.innerHTML,/<path/);
});
