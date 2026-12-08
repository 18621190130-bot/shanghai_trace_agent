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
