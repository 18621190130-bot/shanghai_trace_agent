// Decode locally and save a small square raster rather than the original photo.
export async function prepareAvatar(file){
 if(!file||!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>10*1024*1024)throw Error('invalid_avatar');
 const url=URL.createObjectURL(file),img=new Image();
 try{
  img.src=url;await img.decode();
  const side=Math.min(img.naturalWidth,img.naturalHeight);
  if(!side)throw Error('invalid_avatar');
  const canvas=document.createElement('canvas');canvas.width=192;canvas.height=192;
  const ctx=canvas.getContext('2d');ctx.fillStyle='#f5f3ee';ctx.fillRect(0,0,192,192);
  ctx.drawImage(img,(img.naturalWidth-side)/2,(img.naturalHeight-side)/2,side,side,0,0,192,192);
  const result=canvas.toDataURL('image/jpeg',.85);
  if(!result.startsWith('data:image/jpeg;base64,')||result.length>131100)throw Error('invalid_avatar');
  return result;
 }finally{URL.revokeObjectURL(url);}
}
