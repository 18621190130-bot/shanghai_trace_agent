import test from 'node:test';
import assert from 'node:assert/strict';
import {guideWalkingIntervals,mineView,placeName} from '../mine-view.js';
test('walking uses assistant entry instead of manual reorder controls',()=>{
 const task={mine_status:'walking',versions:[],proposals:{},original:[],roles:[],nodes:{},progress:[],preferences:{include:[],text:''},recommendations:[],chat:[],clock:{mode:'real'}};
 const html=mineView({task,state:{screen:'route',lang:'zh'},chatOpen:true});
 assert.match(html,/walk-workspace/);
 assert.match(html,/路线/);
 assert.doesNotMatch(html,/向助手提出路线调整/);
 assert.match(html,/class="mine-chat-launcher"/);
 assert.doesNotMatch(html,/data-mine="access"/);
 assert.doesNotMatch(html,/data-mine="(?:reverse|reorder|move|improve)"/);
 assert.doesNotMatch(html,/id="mine-adjust"/);
});

test('place names use verified official English when available and the map name otherwise',()=>{
 const n={name:'攻略简称',attributes:{name:{value:'店家中文名'}}};
 assert.equal(placeName(n,'en'),'店家中文名');
 n.attributes.official_name_en={status:'known',value:'Official Store'};
 assert.equal(placeName(n,'en'),'Official Store');assert.equal(placeName(n,'zh'),'店家中文名');
});

test('guide preview presents its sequence and confirmation once',()=>{
 const n={node_id:'a',name:'武康路',kind:'segment',status:'verified',attributes:{}};
 const stops=[{node_id:'a'}];
 const task={mine_status:'review',versions:[],proposals:{test:{id:'test',stops,validation:{passed:true,distance_m:1400,walking_minutes:20}}},original:stops,roles:[],nodes:{a:n},preferences:{include:[]}};
 const html=mineView({task,state:{screen:'plan',lang:'en'}});
 assert.match(html,/<h1>Route Preview<\/h1>/);
 assert.doesNotMatch(html,/preview-your-route|preview-theme/);
 assert.match(html,/preview-node-title">Wukang Road</);
 assert.match(html,/data-preview-stop="a"/);
 assert.equal((html.match(/data-mine="confirm"/g)||[]).length,1);
 assert.match(html,/<div class="mine-start preview-actions">[^]*?<button[^>]+data-mine="confirm"/);
 assert.doesNotMatch(html,/<details id="route-preview-adjust"[^>]*\bopen\b/);
 assert.match(html,/\(Optional\)/);
 const empty=mineView({state:{screen:'plan',lang:'en'}});
 assert.match(empty,/Choose files/);
 assert.doesNotMatch(empty,/选择文件/);
});


test('imported route metrics combine the preceding street traversal with the connector',()=>{
 const stops=[{id:'metro',kind:'point'},{id:'street',kind:'segment'},{id:'area',kind:'area'}];
 const leg=(kind,to_node,distance_m,minutes)=>({kind,to_node,distance_m,minutes,status:'verified'});
 const legs=[leg('connector','street',0,0),leg('segment','street',540,7.1),leg('connector','area',260,4)];
 assert.deepEqual(guideWalkingIntervals(stops,legs),{intervals:[null,{metres:0,minutes:0},{metres:800,minutes:11.1}],trailing:null});
 assert.deepEqual(guideWalkingIntervals(stops.slice(0,2),legs).trailing,{metres:540,minutes:7.1});
 assert.deepEqual(guideWalkingIntervals(stops,legs.slice(0,1)).intervals[2],{});
});
