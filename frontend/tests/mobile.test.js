import test from 'node:test';
import assert from 'node:assert/strict';
import {nearestStop} from '../mobile-sheet.js';
import {NavigationController} from '../navigation-controller.js';

test('sheet drag clamps to useful sizes including cancellation and extreme movement',()=>{
  assert.equal(nearestStop(-100),22);assert.equal(nearestStop(44),52);
  assert.equal(nearestStop(1000),88);assert.equal(nearestStop(85),88);
});
test('page changes retain valid navigation but revision changes invalidate it',()=>{
  const state={screen:'route',trip:{trip_id:'walk',state_revision:1,status:'ACTIVE'}};
  const nav=new NavigationController({state,render(){}});nav.sync();
  const guidance={kind:'nearby_detour',availability:'AVAILABLE'};
  nav.guidance=guidance;nav.returnTarget={lat:31.2,lng:121.4};
  state.screen='explore';nav.sync();assert.equal(nav.guidance,guidance);
  state.screen='route';nav.sync();assert.equal(nav.guidance,guidance);
  assert.deepEqual(nav.returnTarget,{lat:31.2,lng:121.4});
  state.trip.state_revision++;nav.sync();assert.equal(nav.guidance,null);
});

import {sdkPath} from '../amap-sdk.js';
test('SDK path conversion cannot mutate domain route or guidance geometry',()=>{
  const domain=[[121.4,31.2],[121.5,31.3]];
  const handedToSDK=sdkPath(domain);handedToSDK[0]={lng:121.4,lat:31.2};handedToSDK.reverse();
  assert.deepEqual(domain,[[121.4,31.2],[121.5,31.3]]);
  const objects=[{lng:121.4,lat:31.2}];assert.deepEqual(sdkPath(objects),[[121.4,31.2]]);
});

import {continuousHeading} from '../user-location-marker.js';
test('bearing crosses north by the shortest path and rejects absent heading',()=>{
 assert.equal(continuousHeading(359,1),361);assert.equal(continuousHeading(1,359),-1);
 assert.equal(continuousHeading(null,90),90);assert.equal(continuousHeading(90,null),null);
});

import {HeadingTracker} from '../location-heading.js';
test('heading defaults on, retries gesture-only permission and remembers denial',async()=>{
 const oldWindow=globalThis.window,oldSecure=globalThis.isSecureContext,oldAPI=globalThis.DeviceOrientationEvent;
 try{
  globalThis.window={addEventListener(){},removeEventListener(){}};globalThis.isSecureContext=true;
  let calls=0,gesture=false;globalThis.DeviceOrientationEvent={requestPermission(){calls++;if(!gesture)throw Error('gesture required');return Promise.resolve('granted');}};
  const tracker=new HeadingTracker(()=>{});assert.equal(await tracker.enable(),false);gesture=true;
  assert.equal(await tracker.enable(),true);assert.equal(calls,2);tracker.stop();assert.equal(await tracker.enable(),true);assert.equal(calls,2);tracker.stop();
  let denials=0;globalThis.DeviceOrientationEvent={requestPermission(){denials++;return Promise.resolve('denied');}};
  const denied=new HeadingTracker(()=>{});assert.equal(await denied.enable(),false);assert.equal(await denied.enable(),false);assert.equal(denials,1);
 }finally{globalThis.window=oldWindow;globalThis.isSecureContext=oldSecure;globalThis.DeviceOrientationEvent=oldAPI;}
});
