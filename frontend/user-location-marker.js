// A steady location dot with an external bearing tip; never pulse or replace on heading.
export function userSymbol(){
  return '<span class="location-symbol" aria-hidden="true"><i class="location-bearing" hidden><i class="location-tip"></i></i><i class="location-dot"></i></span>';
}
export function continuousHeading(previous,heading){
  if(!Number.isFinite(heading))return null;
  return Number.isFinite(previous)?previous+((heading-previous+540)%360+360)%360-180:heading;
}
export function updateUserSymbol(element,heading){
  const bearing=element.querySelector('.location-bearing');if(!bearing)return;
  bearing.hidden=!Number.isFinite(heading);
  if(bearing.hidden)return;
  const previous=bearing.dataset.angle===undefined?null:Number(bearing.dataset.angle);
  const angle=continuousHeading(previous,heading);
  bearing.style.transform=`rotate(${angle}deg)`;bearing.dataset.angle=String(angle);
}
