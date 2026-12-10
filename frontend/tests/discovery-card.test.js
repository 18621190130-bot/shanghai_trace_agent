import test from 'node:test';
import assert from 'node:assert/strict';
import {DiscoveryCard} from '../discovery-card.js';

test('only foreground, intersecting, idle time counts; reopen restarts exposure',()=>{
 let time=0,rendered=0,observe,visibility;
 globalThis.document={hidden:false,addEventListener(name,fn){visibility=fn;}};
 globalThis.IntersectionObserver=class{
  constructor(fn){observe=ratio=>fn([{intersectionRatio:ratio}]);}
  observe(){}
  disconnect(){}
 };
 globalThis.matchMedia=()=>({matches:false});
 const card={isConnected:true,matches:()=>false,contains:()=>false};
 const state=new DiscoveryCard(()=>rendered++);
 state.clock=()=>time;
 state.bind(card,'candidate');
 observe(1);
 time=5000;document.hidden=true;visibility();
 time=60000;document.hidden=false;visibility();
 time=63000;card.onpointerdown();
 time=95000;card.onpointerup();
 time=97000;observe(0);
 time=120000;observe(1);
 time=125000;state.sync();
 assert.equal(state.expanded,false);
 assert.equal(rendered,1);
 state.reopen();
 assert.equal(state.expanded,true);
 assert.equal(state.elapsed,0);
 assert.equal(rendered,2);
 state.bind(null,null);
});


test('an updated walking cost preserves the fifteen-second visibility budget',()=>{
 let time=0,observe;
 globalThis.document={hidden:false,addEventListener(){}};
 globalThis.IntersectionObserver=class{
  constructor(fn){observe=ratio=>fn([{intersectionRatio:ratio}]);}
  observe(){}
  disconnect(){}
 };
 globalThis.matchMedia=()=>({matches:false});
 const card={isConnected:true,matches:()=>false,contains:()=>false};
 const state=new DiscoveryCard(()=>{});
 const first={node_id:'cafe'},passed={...first,off_route:{extra_minutes:5}};
 state.clock=()=>time;
 assert.deepEqual(state.update('walk',first),{item:first});
 state.bind(card,first.node_id);
 observe(1);
 time=1000;
 assert.deepEqual(state.update('walk',passed),{item:passed});
 time=14999;state.sync();
 assert.equal(state.expanded,true);
 assert.deepEqual(state.update('walk',passed),{item:passed});
 time=15000;state.sync();
 assert.equal(state.expanded,false);
 assert.equal(state.update('walk',null),null);
 state.bind(null,null);
});

test('a refreshed page restores the previous exposure and collapse state',()=>{
 globalThis.document={hidden:false,addEventListener(){}};
 const state=new DiscoveryCard(()=>{});
 state.update('walk',{node_id:'cafe'},9000);
 assert.equal(state.expanded,true);
 assert.equal(state.elapsed,9000);
 state.update('walk',{node_id:'shop'},15000);
 assert.equal(state.expanded,false);
 assert.equal(state.update('walk',null),null);
});
