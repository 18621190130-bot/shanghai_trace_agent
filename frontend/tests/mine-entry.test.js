import test from 'node:test';
import assert from 'node:assert/strict';
import {MineController} from '../mine-controller.js';

test('a cached review cannot become a new draft or a walk',async()=>{
 const controller=Object.create(MineController.prototype);
 Object.assign(controller,{state:{screen:'route',form:{mode:'make_it_mine'}},draft:null,walk:null,active:true,restoreId:'old'});
 controller.request=async path=>path==='/tasks'?{tasks:[{id:'old',status:'ready'}]}:{id:'old',mine_status:'ready'};
 await controller.restore();
 assert.equal(controller.task,null);assert.ok(!controller.isActive());
 controller.state.screen='plan';assert.ok(controller.isActive());assert.equal(controller.task,null);
});
test('planning and walking hold independent tasks',()=>{
 const c=Object.create(MineController.prototype);
 c.state={screen:'plan',form:{mode:'make_it_mine'}};c.active=true;
 c.walk={id:'started',mine_status:'walking'};c.task={id:'new',mine_status:'review'};
 c.state.screen='route';assert.equal(c.task.id,'started');assert.ok(c.isActive());
 c.state.screen='plan';assert.equal(c.task.id,'new');
});
