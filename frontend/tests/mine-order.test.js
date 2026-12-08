import test from 'node:test';
import assert from 'node:assert/strict';
import {mineView,placeName} from '../mine-view.js';
test('walking uses assistant entry instead of manual reorder controls',()=>{
 const task={mine_status:'walking',versions:[],proposals:{},original:[],roles:[],nodes:{},preferences:{include:[],text:''},recommendations:[],chat:[],clock:{mode:'real'}};
 const html=mineView({task,screen:'route',chatOpen:true});
 assert.match(html,/行程总览/);
 assert.match(html,/向助手提出路线调整/);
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
 assert.match(html,/<header class="mine-heading"><h1>Your guide<\/h1><p>Wukang Road/);
 assert.equal((html.match(/data-mine="confirm"/g)||[]).length,1);
 assert.match(html,/<div class="mine-start"><button[^>]+data-mine="confirm"/);
 assert.doesNotMatch(html,/<h2>Route preview/);
 const empty=mineView({state:{screen:'plan',lang:'en'}});
 assert.match(empty,/Choose files/);
 assert.doesNotMatch(empty,/选择文件/);
});
