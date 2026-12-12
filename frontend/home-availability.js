const DAY_MS=86400000;
const shanghai=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',
 day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const midnight=date=>Date.parse(date+'T00:00:00Z');
const dayAt=value=>new Date(value).toISOString().slice(0,10);
export function timeOfDayMinutes(value){
 const [hour,minute]=value.split(':').map(Number);
 return hour*60+minute;
}

function verifiedDate(value){
 const epoch=midnight(value);
 return Number.isFinite(epoch)&&dayAt(epoch)===value?value:null;
}

function dateProgress(from,through,today){
 // The published range includes the whole final Shanghai calendar day.
 const start=Date.parse(from+'T00:00:00+08:00');
 const end=Date.parse(through+'T00:00:00+08:00')+DAY_MS;
 return Math.floor(100*(today.timestamp-start)/(end-start));
}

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
 if(!status?.can_preview||today.timestamp>=Date.parse(status.evidence_expires_at))return null;
 const from=verifiedDate(status.activity_from),through=verifiedDate(status.activity_through);
 if(through&&today.date>through)return null;
 const calendar=walk.home_calendar,days=calendar?.days;
 const session=Date.parse(calendar?.session_start);
 const timed=Number.isFinite(session);
 const stillWaiting=(from&&today.date<from)||(timed&&today.timestamp<session);
 const daysLeft=through?(midnight(through)-today.epoch)/DAY_MS:null;
 const hours=days?.[today.date]?.map(([start,end])=>[timeOfDayMinutes(start),timeOfDayMinutes(end)]);
 const nextOpen=Object.entries(days||{}).find(([date,windows])=>date>today.date&&windows.length)?.[0];
 const period={from,through,daysLeft,nextOpen,progress:null};
 if(stillWaiting)return {...period,badge:'coming',opening:'not_started',startsOn:timed?shanghaiToday(new Date(session)).date:from};

 let opening='unknown';
 if(calendar?.basis==='daylight_public_path')opening='daylight';
 else if(timed)opening='timed';
 else if(hours){
  if(hours.some(([start,end])=>start<=today.minute&&today.minute<end))opening='open';
  else if(hours.some(([start])=>today.minute<start))opening='later';
  else opening=hours.length?'closed_now':'closed_today';
 }
 if(walk.theme==='seasonal')return {...period,badge:'season',opening};
 const weekend=nextOpen&&nextOpen<=today.weekEnd&&[0,6].includes(new Date(midnight(nextOpen)).getUTCDay());
 const badge=daysLeft!==null&&daysLeft<=3?'ending':opening==='open'?'happening':
  opening==='later'?'later':weekend?'weekend':opening==='timed'?'session':'scheduled';
 const startsOn=from===today.date&&['later','closed_today'].includes(opening)?
  (opening==='closed_today'?nextOpen||from:from):null;
 const progress=!startsOn&&from&&through&&from<=through&&['festival','whats_on'].includes(walk.theme)?
  dateProgress(from,through,today):null;
 return {...period,badge,opening,startsOn,progress};
}
