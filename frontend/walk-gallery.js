import {icon} from './components.js';
import {escapeHTML as e} from './lib.js';

const local=(lang,en,zh)=>lang==='zh'?zh:en;
const count=(index,length)=>`${index+1}/${length}`;

export function detailPhoto(photo,cls='',eager=false,decorative=false){
 const alt=decorative?'':photo?.alt;
 return `<div class="image-slot story-photo ${cls}">
  <span class="story-photo-placeholder" aria-hidden="true">${icon('image')}</span>
  ${photo?.src?`<img src="${e(photo.src)}" alt="${e(alt)}" loading="${eager?'eager':'lazy'}" referrerpolicy="no-referrer" decoding="async">`:''}
 </div>`;
}

function steps(lang){
 return [-1,1].map(step=>{
  const label=step<0?local(lang,'Previous photo','上一张照片'):local(lang,'Next photo','下一张照片');
  return `<button class="story-gallery-step" type="button" data-gallery-step="${step}" aria-label="${label}">${icon('chevron')}</button>`;
 }).join('');
}

export function detailGallery(photos,selected,lang){
 const length=photos.length,index=Math.min(selected||0,Math.max(0,length-1));
 const title=local(lang,'Route photos','路线照片'),photo=photos[index];
 if(!photo)return `<div class="story-gallery-frame">${detailPhoto(null)}</div>`;
 const counter=`<span class="story-gallery-count" data-gallery-count aria-hidden="true">${count(index,length)}</span>`;
 const arrows=length>1?steps(lang):'';
 const thumbs=length>1?`<div class="story-gallery-thumbs" role="group" aria-label="${local(lang,'Photo thumbnails','照片缩略图')}">
  ${photos.map((row,i)=>{
   const label=[local(lang,'Photo','照片')+' '+count(i,length),row.alt].filter(Boolean).join(' · ');
   return `<button type="button" data-gallery-thumb="${i}" data-src="${e(row.src)}" data-alt="${e(row.alt)}"
    aria-label="${e(label)}" aria-pressed="${i===index}">${detailPhoto(row,'',false,true)}</button>`;
  }).join('')}</div>`:'';
 return `<section class="story-gallery" data-detail-gallery aria-label="${title}">
  <div class="story-gallery-frame">
   <button type="button" class="story-gallery-open" data-gallery-open data-src="${e(photo.src)}" data-alt="${e(photo.alt)}"
    aria-label="${e(local(lang,'Open full-screen photo','查看大图')+(photo.alt?' · '+photo.alt:''))}">
    ${detailPhoto(photo,'',true)}<span class="story-gallery-expand" aria-hidden="true">${icon('fit')}</span>
   </button>${arrows}${counter}
  </div>
  ${thumbs}
  <dialog class="story-lightbox" data-gallery-lightbox aria-label="${title}">
   <div class="story-lightbox-frame">${detailPhoto(null)}${arrows}${counter}
    <button class="story-lightbox-close" type="button" autofocus data-gallery-close
     aria-label="${local(lang,'Close photo viewer','关闭大图')}">${icon('close')}</button>
   </div>
  </dialog>
 </section>`;
}

function showPhoto(slot,photo){
 let image=slot.querySelector('img');
 if(!image){
  image=document.createElement('img');
  image.referrerPolicy='no-referrer';
  image.decoding='async';
  slot.append(image);
 }
 image.alt=photo.alt;
 image.src=photo.src;
}

export function bindDetailGallery(root,story,lang,signal){
 const gallery=root.querySelector('[data-detail-gallery]');
 if(!gallery)return;
 const open=gallery.querySelector('[data-gallery-open]'),main=open.querySelector('.story-photo');
 const dialog=gallery.querySelector('dialog'),preview=dialog.querySelector('.story-photo');
 const thumbs=[...gallery.querySelectorAll('[data-gallery-thumb]')],strip=thumbs[0]?.parentElement;
 const photos=(thumbs.length?thumbs:[open]).map(button=>({src:button.dataset.src,alt:button.dataset.alt}));
 let selected=Math.min(story.photoIndex||0,photos.length-1);

 // Keep the strip stationary. Narrow the frame for upright photos instead of cropping their subjects.
 const frame=open.closest('.story-gallery-frame');
 const fitFrame=()=>{
  const img=main.querySelector('img');
  if(img?.naturalHeight)frame.style.setProperty('--photo-ratio',Math.max(.55,img.naturalWidth/img.naturalHeight*1.08));
 };
 main.addEventListener('load',fitFrame,{capture:true,signal});
 fitFrame();
 const revealThumb=()=>{
  if(!strip)return;
  const {left,right}=thumbs[selected].getBoundingClientRect(),viewport=strip.getBoundingClientRect();
  if(left<viewport.left)strip.scrollLeft+=left-viewport.left;
  if(right>viewport.right)strip.scrollLeft+=right-viewport.right;
 };
 const select=index=>{
  story.photoIndex=selected=(index+photos.length)%photos.length;
  showPhoto(main,photos[selected]);
  const alt=photos[selected].alt;
  open.setAttribute('aria-label',local(lang,'Open full-screen photo','查看大图')+(alt?' · '+alt:''));
  if(dialog.open)showPhoto(preview,photos[selected]);
  gallery.querySelectorAll('[data-gallery-count]').forEach(counter=>counter.textContent=count(selected,photos.length));
  thumbs.forEach((button,i)=>button.setAttribute('aria-pressed',String(i===selected)));
  revealThumb();
 };
 revealThumb();
 gallery.addEventListener('click',event=>{
  const button=event.target.closest('button');
  if(button?.matches('[data-gallery-thumb]'))select(Number(button.dataset.galleryThumb));
  if(button?.matches('[data-gallery-step]'))select(selected+Number(button.dataset.galleryStep));
  if(button===open){showPhoto(preview,photos[selected]);dialog.showModal();}
  if(button?.matches('[data-gallery-close]')||event.target===dialog)dialog.close();
 },{signal});
 gallery.addEventListener('keydown',event=>{
  if(photos.length<2||!['ArrowLeft','ArrowRight'].includes(event.key))return;
  event.preventDefault();
  select(selected+(event.key==='ArrowLeft'?-1:1));
  if(event.target.matches('[data-gallery-thumb]'))thumbs[selected].focus({preventScroll:true});
 },{signal});
 dialog.addEventListener('close',()=>open.focus({preventScroll:true}),{signal});
}
