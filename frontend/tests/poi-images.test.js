import test from 'node:test';import assert from 'node:assert/strict';
import {resolvePoiImage,safePoiImageUrl,atlasPhoto,bindImageFallbacks} from '../poi-images.js';import {imageSlot} from '../components.js';
const poi={name_en:'Wukang Mansion',name_zh:'武康大楼'};
const row={poi_id:'p13',route_role:'supporting_stop',source:'AMAP',status:'AVAILABLE',reviewed:true,image_url:'https://store.is.autonavi.com/example.jpg'};
const resolve=(r=row,extra={})=>resolvePoiImage('p13',{manifest:{records:[r]},poi,...extra});
test('curated has priority and provider cannot fill anchor slots',()=>{assert.equal(resolve(row,{curated:{p13:{src:'/assets/curated.webp'}}}).source,'CURATED');assert.equal(resolve({...row,route_role:'anchor'}).src,null);assert.equal(resolve({...row,route_role:'anchor',source:'CURATED',image_url:'/assets/curated.webp'}).source,'CURATED');});
test('reviewed AMap, manual and fallback resolve consistently',()=>{assert.equal(resolve().source,'AMAP');assert.equal(resolve({...row,reviewed:false}).src,null);assert.equal(resolve({...row,source:'MANUAL_WEB',image_url:'/assets/poi-images/p13.webp'}).source,'MANUAL_WEB');assert.equal(resolve({...row,status:'REJECTED'}).src,null);assert.equal(resolve({...row,image_url:'javascript:alert(1)'}).src,null);});
test('bilingual alt uses Core names rather than provider titles',()=>{assert.equal(resolve().alt,'Wukang Mansion');assert.equal(resolve(row,{lang:'zh'}).alt,'武康大楼');});
test('only approved provider HTTPS domains or local assets are accepted',()=>{for(const value of ['http://store.is.autonavi.com/a.jpg','https://amap.com.evil.test/a.jpg','https://user:password@amap.com/a.jpg','https://evil.test/a.jpg'])assert.equal(safePoiImageUrl(value,'AMAP'),null);});
test('slots retain fallback structure behind images',()=>{const markup=imageSlot(resolve(),'Wukang Mansion','gallery-image');assert.match(markup,/class="slot-frame"/);assert.match(markup,/class="slot-label"/);assert.match(markup,/alt="Wukang Mansion"/);assert.match(markup,/referrerpolicy="no-referrer"/);});

test('atlas uses versioned thumbnails and keeps the original as a one-time fallback',()=>{
 const original={src:'/assets/poi-images/p2.png',source:'CURATED'};
 const card=atlasPhoto(original);
 assert.match(card.src,/^\/assets\/atlas\/p2\.[0-9a-f]{12}\.webp$/);
 const eager=imageSlot(card,'','gallery-image','',true);
 assert.ok(eager.includes(' src="'+card.src+'"'));
 assert.match(eager,/fetchpriority="high"/);
 assert.ok(imageSlot(original).includes(' src="'+original.src+'"'));
 let onError,removed=false;
 bindImageFallbacks({addEventListener:(_,handler)=>onError=handler});
 const img={tagName:'IMG',closest:()=>true,dataset:{original:card.original},parentElement:{dataset:{}},remove:()=>{removed=true}};
 onError({target:img});assert.equal(img.src,original.src);assert.equal(removed,false);
 onError({target:img});assert.equal(removed,true);
});

test('offscreen gallery thumbnails defer requests without proxying provider images',()=>{
 const external=resolve();
 assert.equal(atlasPhoto(external),external);
 const html=imageSlot(external,'','gallery-image');
 assert.ok(html.includes('data-atlas-src="'+row.image_url+'"'));
 assert.doesNotMatch(html,/ src="/);
});
