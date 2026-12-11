import assert from 'node:assert/strict';
import test from 'node:test';
import {homeWalkStatus,shanghaiToday} from '../home-availability.js';

function fixture(overrides={}){
 return {theme:'festival',
  availability:{can_preview:true,status:'upcoming',activity_from:'2026-12-01',activity_through:'2026-12-27',
   evidence_expires_at:'2026-12-28T00:00:00+08:00',next_slot:{date:'2026-12-12'}},
  home_calendar:{basis:'published_hours',days:{'2026-12-11':[['15:00','20:00']],'2026-12-12':[['11:00','20:00']]}},...overrides};
}
const time=value=>shanghaiToday(new Date(value));

test('an open activity can have its next walk departure tomorrow',()=>{
 const status=homeWalkStatus(fixture(),time('2026-12-11T09:00:00Z'));
 assert.equal(status.badge,'happening');
 assert.equal(status.opening,'open');
 assert.equal(status.daysLeft,16);
});

test('daily hours, a weekend opening and a genuinely future start get different labels',()=>{
 const walk=fixture();
 assert.equal(homeWalkStatus(walk,time('2026-12-11T06:59:00Z')).badge,'later');
 assert.equal(homeWalkStatus(walk,time('2026-12-11T12:00:00Z')).badge,'weekend');
 walk.home_calendar.days['2026-12-11']=[];
 assert.equal(homeWalkStatus(walk,time('2026-12-11T09:00:00Z')).opening,'closed_today');
 walk.availability.activity_from='2026-12-12';
 assert.equal(homeWalkStatus(walk,time('2026-12-11T09:00:00Z')).badge,'coming');
});

test('seasonal viewing remains distinct from venue hours and stops when evidence expires',()=>{
 const walk=fixture({theme:'seasonal'});
 walk.home_calendar.basis='daylight_public_path';
 assert.equal(homeWalkStatus(walk,time('2026-12-11T11:00:00Z')).opening,'daylight');
 assert.equal(homeWalkStatus(walk,time('2026-12-11T11:00:00Z')).badge,'season');
 walk.availability.evidence_expires_at='2026-12-11T19:00:00+08:00';
 assert.equal(homeWalkStatus(walk,time('2026-12-11T11:00:00Z')),null);
});

test('ending days and the current week roll over at Shanghai midnight',()=>{
 const local=time('2026-12-27T16:00:00Z');
 assert.deepEqual([local.date,local.weekStart,local.weekEnd],['2026-12-28','2026-12-28','2027-01-03']);
 const walk=fixture();
 walk.home_calendar.days['2026-12-27']=[['12:00','19:00']];
 const last=homeWalkStatus(walk,time('2026-12-27T08:00:00Z'));
 assert.equal(last.badge,'ending');
 assert.equal(last.daysLeft,0);
 assert.equal(homeWalkStatus(walk,local),null);
});

test('dated activities show elapsed Shanghai calendar time across years, even on a closed day',()=>{
 const walk=fixture({theme:'whats_on'});
 Object.assign(walk.availability,{activity_from:'2026-12-30',activity_through:'2027-01-02',evidence_expires_at:'2027-01-03T00:00:00+08:00'});
 walk.home_calendar.days={'2027-01-01':[]};
 const newYear=homeWalkStatus(walk,time('2026-12-31T16:00:00Z'));
 assert.deepEqual([newYear.progress,newYear.daysLeft,newYear.opening],[50,1,'closed_today']);
 const last=homeWalkStatus(walk,time('2027-01-02T15:59:59Z'));
 assert.deepEqual([last.progress,last.daysLeft,last.badge],[99,0,'ending']);
 assert.equal(homeWalkStatus(walk,time('2027-01-02T16:00:00Z')),null);
});

test('first opening, timed sessions and incomplete ranges never show unearned progress',()=>{
 const walk=fixture();
 Object.assign(walk.availability,{activity_from:'2026-12-11',activity_through:'2026-12-11'});
 const before=homeWalkStatus(walk,time('2026-12-11T06:59:00Z'));
 assert.deepEqual([before.startsOn,before.progress],['2026-12-11',null]);
 assert.equal(homeWalkStatus(walk,time('2026-12-11T10:00:00Z')).progress,75);
 walk.availability.activity_through='2026-12-12';
 walk.home_calendar.session_start='2026-12-12T12:00:00+08:00';
 const session=homeWalkStatus(walk,time('2026-12-11T10:00:00Z'));
 assert.deepEqual([session.startsOn,session.progress],['2026-12-12',null]);
 delete walk.home_calendar.session_start;
 delete walk.availability.activity_through;
 assert.equal(homeWalkStatus(walk,time('2026-12-11T10:00:00Z')).progress,null);
 assert.equal(homeWalkStatus(fixture({theme:'seasonal'}),time('2026-12-11T10:00:00Z')).progress,null);
});
