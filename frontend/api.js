export class ApiError extends Error {constructor(code){super(code);this.code=code;}}
let tripContext=()=>null;
export function setTripContext(read){tripContext=read;}
export async function request(path,body,options={}) {
  if(body&&['/api/generate','/api/clarify','/api/trip/action','/api/trip/turn','/api/guidance/direction'].includes(path))body={...body,expected_current_trip_id:tripContext()};
  let response;
  try {response=await fetch(path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,signal:options.signal,credentials:'same-origin'});}
  catch(error){if(error.name==='AbortError')throw error;throw new ApiError('networkError');}
  let data;
  try{data=await response.json();}catch{throw new ApiError('server_error');}
  if(!response.ok)throw new ApiError(data.error||'server_error');
  return data;
}
export const api={curated:()=>request('/api/curated'),bootstrap:()=>request('/api/bootstrap'),generate:body=>request('/api/generate',body),
  shanghaiNow:()=>request('/api/shanghai-now'),nowDetail:id=>request('/api/shanghai-now/'+encodeURIComponent(id)),
  clarify:body=>request('/api/clarify',body),action:body=>request('/api/trip/action',body),
  turn:body=>request('/api/trip/turn',body),reality:body=>request('/api/reality',body),poi:poi_id=>request('/api/poi',{poi_id}),
  nearby:body=>request('/api/nearby',body),content:()=>request('/content.json')};
