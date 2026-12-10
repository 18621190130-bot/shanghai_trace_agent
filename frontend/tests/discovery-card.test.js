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

test('three-place bundle counts only each active slide and preserves the initial timer',()=>{
 let time=0,observe,visibility,refreshed=0;
 globalThis.document={hidden:false,addEventListener(name,fn){visibility=fn;}};
 globalThis.IntersectionObserver=class{constructor(fn){observe=ratio=>fn([{intersectionRatio:ratio}]);}observe(){}disconnect(){}};
 globalThis.matchMedia=()=>({matches:false});
 const card={isConnected:true,matches:()=>false,contains:()=>false};
 const reports=[];
 const state=new DiscoveryCard(()=>refreshed++,15000,(...args)=>reports.push(args));
 state.clock=()=>time;
 const items=['a','b','c'].map(node_id=>({node_id}));
 const event={id:'bundle_a',status:'expanded',required_ms:25000,initial_count:3};
 state.updateBundle('walk',event,items);state.bind(card,event.id);observe(1);
 time=6000;state.select('b');
 time=10000;state.setScrolling(true);
 time=30000;state.setScrolling(false);
 time=33000;document.hidden=true;visibility();
 time=90000;document.hidden=false;visibility();state.select('c');
 // Removing a different, passed slide cannot reduce the original 25 s limit.
 state.updateBundle('walk',event,items.slice(1));
 time=101999;state.sync();assert.equal(state.expanded,true);
 time=102000;state.sync();assert.equal(state.expanded,false);
 assert.equal(refreshed,1);assert.equal(state.total,25000);
 assert.deepEqual(reports.at(-1),['walk','bundle_a',25000,{a:6000,b:7000,c:12000},true]);
 state.bind(null,null);
});

test('two-place bundle restores visibility and does not reopen on position updates',()=>{
 globalThis.document={hidden:false,addEventListener(){}};
 const c=new DiscoveryCard(()=>{});
 const items=['a','b'].map(node_id=>({node_id}));
 const e={id:'bundle_two',initial_count:2,status:'expanded',required_ms:20000};
 c.updateBundle('walk',e,items,12000,{a:7000,b:5000});
 assert.equal(c.visibleMs,20000);assert.equal(c.elapsed,12000);
 c.select('b');assert.equal(c.updateBundle('walk',e,items).item.node_id,'b');
 c.updateBundle('walk',{...e,status:'collapsed'},items,20000);
 assert.equal(c.expanded,false);
 c.reopen();c.updateBundle('walk',{...e,status:'collapsed'},items,20000);
 assert.equal(c.expanded,true);
 c.bind(null,null);
});
