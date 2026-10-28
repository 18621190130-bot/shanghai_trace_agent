import test from 'node:test';
import assert from 'node:assert/strict';
import {newSetup,setupError,matchesPlace,markExplicit} from '../setup-state.js';
test('mode defaults and independent input contracts',()=>{
 const plan=newSetup(),places=newSetup('places_in_mind'),surprise=newSetup('surprise_me');
 assert.equal(plan.time,180);assert.deepEqual(plan.interests,[]);assert.equal(plan.zone,'');
 assert.equal(setupError(plan),'setupPreferenceRequired');plan.text='Peaceful afternoon';assert.equal(setupError(plan),null);
 plan.text='';plan.interests=['art'];assert.equal(setupError(plan),null);
 assert.equal(setupError(places),'chooseMust');places.places=['p1'];assert.equal(setupError(places),null);
 assert.equal(surprise.time,120);assert.equal(surprise.pace,'standard');assert.equal(setupError(surprise),null);
 markExplicit(plan,'available_minutes');markExplicit(plan,'available_minutes');assert.deepEqual(plan.explicit,['available_minutes']);assert.deepEqual(surprise.explicit,[]);
});
test('global name/alias search normalizes case, spacing and basic typos',()=>{
 const p={name_en:'Wukang Mansion',name_zh:'武康大楼',aliases:['Normandie Apartments']};
 for(const q of [' WU KANG ','武康','normandie','Wukang Mansio']){
  assert.ok(matchesPlace(p,q),q);
 }
 assert.equal(matchesPlace(p,'unlisted xyz'),false);
 assert.ok(matchesPlace({name_en:'Gate M West Bund Dream Center'},'gate m dream centre'));
});
