// Presentation only: never changes trip order, progress, or navigation.
export const SHEET_STOPS = [22, 52, 88];
export function nearestStop(value) {
  return SHEET_STOPS.reduce((best, stop) => Math.abs(stop-value)<Math.abs(best-value)?stop:best);
}
export function bindMobileSheet({state, onResize}) {
  const workspace=document.querySelector('.workspace');
  const panel=workspace?.querySelector('.itinerary-panel');
  const handle=workspace?.querySelector('.sheet-handle');
  if(!handle)return;
  const apply=value=>{
    workspace.style.setProperty('--sheet-height',`${value}%`);
    handle.setAttribute('aria-valuenow',String(value));
    handle.setAttribute('aria-valuetext',(state.lang==='zh'?{22:'地图优先',52:'地图与行程',88:'完整行程'}:{22:'Map focus',52:'Map and itinerary',88:'Full itinerary'})[nearestStop(value)]);
    workspace.dataset.sheet=String(value);
    if(value===22)panel.scrollTop=0;
  };
  const settle=value=>{state.sheetStop=nearestStop(value);apply(state.sheetStop);onResize?.();};
  apply(state.sheetStop||52);
  let drag=null;
  handle.onpointerdown=event=>{
    if(event.button!==0||!matchMedia('(max-width:760px), (max-width:1024px) and (pointer:coarse)').matches)return;
    drag={id:event.pointerId,y:event.clientY,start:state.sheetStop||52,height:workspace.clientHeight};
    handle.setPointerCapture(event.pointerId);event.preventDefault();
  };
  handle.onpointermove=event=>{
    if(!drag||event.pointerId!==drag.id)return;
    apply(Math.max(22,Math.min(88,drag.start+(drag.y-event.clientY)/drag.height*100)));
  };
  handle.onpointerup=event=>{
    if(!drag||event.pointerId!==drag.id)return;
    const delta=drag.y-event.clientY;
    const value=Math.abs(delta)<8?SHEET_STOPS[(SHEET_STOPS.indexOf(drag.start)+1)%3]:drag.start+delta/drag.height*100;
    drag=null;settle(value);
  };
  handle.onpointercancel=()=>{drag=null;settle(state.sheetStop||52);};
  handle.onkeydown=event=>{
    const index=SHEET_STOPS.indexOf(state.sheetStop||52);
    const values={ArrowUp:SHEET_STOPS[Math.min(2,index+1)],ArrowDown:SHEET_STOPS[Math.max(0,index-1)],Home:22,End:88};
    if(event.key in values){event.preventDefault();settle(values[event.key]);}
  };
  // Focused fields must remain reachable above the software keyboard.
  panel.addEventListener('focusin',event=>{
    if(matchMedia('(max-width:760px), (max-width:1024px) and (pointer:coarse)').matches&&event.target.matches('input:not([type=checkbox]):not([type=radio]),textarea,select'))settle(88);
  });
}
