import test from 'node:test';
import assert from 'node:assert/strict';
import {mineView} from '../mine-view.js';
test('walking uses assistant entry instead of manual reorder controls',()=>{
 const task={mine_status:'walking',versions:[],proposals:{},original:[],roles:[],nodes:{},preferences:{include:[],text:''},recommendations:[],chat:[],clock:{mode:'real'}};
 const html=mineView({task,screen:'route',chatOpen:true});
 assert.match(html,/Smart Start 只带你前往首站/);
 assert.match(html,/向助手提出路线调整/);
 assert.match(html,/调序方案需你确认/);
 assert.doesNotMatch(html,/data-mine="(?:reverse|reorder|move|improve)"/);
 assert.doesNotMatch(html,/id="mine-adjust"/);
});
