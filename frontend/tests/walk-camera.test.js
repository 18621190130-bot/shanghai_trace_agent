import test from 'node:test';
import assert from 'node:assert/strict';
import {routeBearing,forwardCenter,rotateOffset} from '../walk-camera.js';
import {project} from '../lib.js';

const start=[121.47,31.23];
test('each cardinal direction puts the walking point at 70% and the route above it',()=>{
 for(const [heading,dx,dy] of [[0,0,1],[90,1,0],[180,0,-1],[270,-1,0]]){
  const end=[start[0]+dx*.001,start[1]+dy*.001];
  const bearing=routeBearing([start,start,end],start);
  assert.equal(bearing,heading);
  const center=project(...forwardCenter(start,bearing,600,17),17);
  const screen=p=>{const [x,y]=project(...p,17);return rotateOffset(x-center[0],y-center[1],-bearing);};
  const [x,y]=screen(start);
  assert.ok(Math.abs(x)<.01&&Math.abs(y-120)<.01);
  assert.ok(screen(end)[1]<y);
 }
});
test('turns, branch return, end and insufficient geometry',()=>{
 const turn=[121.471,31.23],end=[121.471,31.231];
 assert.equal(routeBearing([start,turn,end],turn),0);
 assert.equal(routeBearing([end,turn,start],turn),270);
 assert.equal(routeBearing([start,turn],turn),90);
 assert.equal(routeBearing([start,turn],end),null);
 assert.equal(routeBearing([start],start),null);
});
