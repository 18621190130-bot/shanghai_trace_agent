export function newSetup(mode='plan_for_me'){
 return {mode,time:mode==='surprise_me'?120:180,pace:'standard',zone:'',browseZone:'',interests:[],places:[],start:'',text:'',query:'',explicit:[],error:null,moreOpen:false};
}
export function markExplicit(form,field){if(!form.explicit.includes(field))form.explicit.push(field);}
const normalize=s=>String(s||'').normalize('NFKC').toLowerCase().replace(/\bcentre\b/g,'center').replace(/[\s’'\-–—·.,()（）]+/gu,'');
function withinOneEdit(a,b){if(Math.abs(a.length-b.length)>1)return false;let i=0,j=0,n=0;while(i<a.length&&j<b.length){if(a[i]===b[j]){i++;j++;continue;}if(++n>1)return false;if(a.length<=b.length)j++;if(a.length>=b.length)i++;}return n+a.length-i+b.length-j<=1;}
export function matchesPlace(p,query){const q=normalize(query);if(!q)return true;const words=String(query).toLowerCase().replace(/\bcentre\b/g,'center').match(/[a-z0-9]+/g)||[];return [p.name_en,p.name_zh,...(p.aliases||[])].some(name=>{const n=normalize(name),tokens=String(name).toLowerCase().replace(/\bcentre\b/g,'center').match(/[a-z0-9]+/g)||[];let pos=0;const shortened=words.length>=2&&words.every(w=>{const at=tokens.indexOf(w,pos);pos=at+1;return at>=0;});return n.includes(q)||shortened||(q.length>=4&&(withinOneEdit(n,q)||String(name).split(/\s+/).some(w=>withinOneEdit(normalize(w),q))));});}
export function setupError(f){if(f.mode==='plan_for_me'&&!f.text.trim()&&!f.interests.length)return 'setupPreferenceRequired';if(f.mode==='places_in_mind'&&!f.places.length)return 'chooseMust';return null;}
