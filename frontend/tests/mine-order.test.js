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
