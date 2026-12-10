import test from 'node:test';import assert from 'node:assert/strict';
import {WalkSimulator,samplePath,meters} from '../walk-simulator.js';
test('continuous distance sampling and end clamping',()=>{const path=[[121.4,31.2],[121.41,31.2],[121.41,31.21]],p=samplePath(path,100);assert.ok(Math.abs(meters(path[0],p)-100)<.1);assert.deepEqual(samplePath(path,99999),path.at(-1));});
test('virtual time advances at chosen speed, pause and held position',()=>{const ticks=[];const sim=new WalkSimulator(x=>ticks.push(x));sim.setPath([[121.4,31.2],[121.41,31.2]]);sim.speed=20;sim.step(.5);assert.equal(sim.elapsed,10);assert.ok(sim.at>12);sim.hold=true;const at=sim.at;sim.step(.5);assert.equal(sim.at,at);assert.equal(sim.elapsed,20);sim.reset();assert.equal(sim.at,0);assert.equal(sim.running,false);});
test('API backpressure freezes simulation rather than losing time',()=>{const sim=new WalkSimulator(()=>assert.fail(),()=>false);sim.setPath([[121,31],[122,31]]);sim.step(1);assert.equal(sim.elapsed,0);});
test('terminal sample pauses only after the server accepts it, and a failed sample can retry',async()=>{
 let reject;
 const sim=new WalkSimulator(()=>new Promise((_,fail)=>{reject=fail;}));
 sim.setPath([[121.4,31.2],[121.400001,31.2]],true,'v-test');sim.running=true;
 const tick=sim.step(.5);
 assert.equal(tick.simulation_step.route_version,'v-test');
 assert.equal(tick.simulation_step.from_m,0);
 assert.equal(sim.pending,true);assert.equal(sim.running,true);assert.equal(sim.step(.5),null);
 reject(Error('stale revision'));await Promise.resolve();
 assert.equal(sim.at,0);assert.equal(sim.elapsed,0);
 sim.onTick=()=>Promise.resolve();sim.running=true;sim.step(.5);await Promise.resolve();
 assert.equal(sim.at,sim.total);assert.equal(sim.running,false);
});
