const DAY_MS=86400000;
const shanghai=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',
 day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const midnight=date=>Date.parse(date+'T00:00:00Z');
const dayAt=value=>new Date(value).toISOString().slice(0,10);
const minutes=value=>{const [hour,minute]=value.split(':').map(Number);return hour*60+minute;};

export function homeClock(asOf){
 const base=Date.parse(asOf),received=performance.now();
 return Number.isFinite(base)?()=>new Date(base+performance.now()-received):()=>new Date();
}

export function shanghaiToday(now){
 const parts=Object.fromEntries(shanghai.formatToParts(now).map(({type,value})=>[type,value]));
 const date=`${parts.year}-${parts.month}-${parts.day}`,epoch=midnight(date);
 const monday=epoch-((new Date(epoch).getUTCDay()+6)%7)*DAY_MS;
 return {date,epoch,minute:Number(parts.hour)*60+Number(parts.minute),timestamp:now.getTime(),
         weekStart:dayAt(monday),weekEnd:dayAt(monday+6*DAY_MS)};
}

export function homeWalkStatus(walk,today){
 const status=walk.availability;
 if(!status?.can_preview||today.date>status.activity_through||
    today.timestamp>=Date.parse(status.evidence_expires_at))return null;
 const calendar=walk.home_calendar,days=calendar?.days;
 const session=Date.parse(calendar?.session_start);
 const stillWaiting=today.date<status.activity_from||(Number.isFinite(session)&&today.timestamp<session);
 const daysLeft=(midnight(status.activity_through)-today.epoch)/DAY_MS;
 const hours=days?.[today.date]?.map(([start,end])=>[minutes(start),minutes(end)]);
 const nextOpen=Object.entries(days||{}).find(([date,windows])=>date>today.date&&windows.length)?.[0];
 if(stillWaiting)return {badge:'coming',opening:'not_started',daysLeft,nextOpen};

 let opening='unknown';
 if(calendar?.basis==='daylight_public_path')opening='daylight';
 else if(Number.isFinite(session))opening='timed';
 else if(hours){
  if(hours.some(([start,end])=>start<=today.minute&&today.minute<end))opening='open';
  else if(hours.some(([start])=>today.minute<start))opening='later';
  else opening=hours.length?'closed_now':'closed_today';
 }
 if(walk.theme==='seasonal')return {badge:'season',opening,daysLeft,nextOpen};
 const weekend=nextOpen&&nextOpen<=today.weekEnd&&[0,6].includes(new Date(midnight(nextOpen)).getUTCDay());
 const badge=daysLeft<=3?'ending':opening==='open'?'happening':
  opening==='later'?'later':weekend?'weekend':opening==='timed'?'session':'scheduled';
 return {badge,opening,daysLeft,nextOpen};
}
