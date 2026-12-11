import {prepareAvatar} from './profile-avatar.js';
import {request} from './api.js';
export {accountView,favoriteButton} from './account-view.js';

export class AccountController{
 constructor({state,render,navigate,bootstrap,onRestore}){Object.assign(this,{state,render,navigate,bootstrap,onRestore});}
 text(en,zh){return this.state.lang==='zh'?zh:en;}
 async call(action,body={}){
  const s=this.state;if(s.accountBusy)return;s.accountBusy=true;s.accountMessage=null;
  const opened=document.querySelector('.account-signin')?.open;
  this.render();if(opened&&document.querySelector('.account-signin'))document.querySelector('.account-signin').open=true;
  try{
   const result=await request('/api/account/'+action,body);
   if(result.account)s.account=result.account;
   if(action==='verify'||action==='logout'){this.avatarEpoch=(this.avatarEpoch||0)+1;s.avatarBusy=false;const editor=document.querySelector('.account-editor');if(editor)editor.open=false;s.auth={};s.profileDraft=null;s.detail=null;s.selected=null;s.entry=null;await this.bootstrap();}
   if(action==='request-code')s.accountMessage=['Code sent. Check your inbox; you can request another in 60 seconds.','验证码已发送，请检查收件箱；60 秒后可重新发送。'];
   if(action==='profile'){s.profileDraft=null;const editor=document.querySelector('.account-editor');if(editor)editor.open=false;s.accountMessage=['Profile updated.','资料已更新。'];}
   if(['restore','restore_record','resume_current'].includes(action)){
    s.trip=result.trip;s.settlement=result.settlement||null;s.mineHistory=result.walk_history||[];
    if(s.data){s.data.mine_task=result.mine_task;s.data.walk_history=s.mineHistory;s.data.settlement=s.settlement;}
    s.detail=null;s.selected=null;s.realityKey=null;await this.onRestore?.(result);this.navigate('route');
   }
  }catch(error){
   const messages={invalid_email:['Enter a valid email.','请输入有效邮箱。'],invalid_code:['The code is incorrect, expired or used. Request a new one if needed.','验证码错误、过期或已使用，请重新获取。'],code_rate_limited:['Please wait before requesting another code.','发送过于频繁，请稍后重试。'],mail_unavailable:['Email is temporarily unavailable. Your guest walks remain saved.','邮件暂时无法发送，游客行程仍已保存。'],account_unavailable:['Account storage is not enabled on this server.','此服务尚未启用账号存储。'],invalid_avatar:['Choose a JPG, PNG or WebP image under 10 MB.','请选择 10 MB 以内的 JPG、PNG 或 WebP 图片。'],invalid_signature:['Keep your signature to 120 characters on one line.','个性签名请控制在 120 字以内，使用一行文字。'],invalid_profile:['Use a nickname of 1–40 characters.','昵称需为 1–40 个字符。'],not_found:['This item is not available in your account.','当前账号无法访问此记录。'],session_expired:['Your session changed. Refresh this page.','会话已变更，请刷新页面。']};
   s.accountMessage=messages[error.code]||['Could not save this change. Please try again.','本次修改未能保存，请重试。'];
   if(s.screen!=='me')s.error='networkError';
  }finally{s.accountBusy=false;this.render();if(opened&&document.querySelector('.account-signin'))document.querySelector('.account-signin').open=true;}
 }
 async action(action,value){
  if(action==='account-avatar-reset'){this.avatarEpoch=(this.avatarEpoch||0)+1;this.state.avatarBusy=false;this.state.profileDraft={...this.state.profileDraft,avatar:'default'};this.render();return;}
  if(action==='account-tab'){this.state.accountTab=value==='places'?'places':'routes';this.render();return;}
  if(action==='account-favorite'){const [kind,target]=value.split(':');await this.call('favorite',{kind,target,saved:!this.state.account?.favorites?.some(f=>f.kind===kind&&f.target===target)});}
  if(action==='account-restore')await this.call('restore',{trip_id:value});
  if(action==='account-record')await this.call('restore_record',{record_id:value});
  if(action==='account-open-current')await this.call('resume_current');
  if(action==='account-logout')await this.call('logout');
  if(action==='account-curated')this.navigate('walk/curated/'+encodeURIComponent(value));
  if(action==='account-now')this.navigate('walk/now/'+encodeURIComponent(value));
 }
 async uploadAvatar(file){
  if(!file)return;const s=this.state,epoch=this.avatarEpoch=(this.avatarEpoch||0)+1;s.avatarBusy=true;s.accountMessage=null;this.render();
  try{const avatar=await prepareAvatar(file);if(epoch===this.avatarEpoch)s.profileDraft={...s.profileDraft,avatar};}
  catch{if(epoch===this.avatarEpoch)s.accountMessage=['Choose a JPG, PNG or WebP image under 10 MB.','请选择 10 MB 以内的 JPG、PNG 或 WebP 图片。'];}
  finally{if(epoch===this.avatarEpoch){s.avatarBusy=false;this.render();}}
 }
 bind(){
  const s=this.state;s.auth||={};
  document.querySelector('#account-nickname')?.addEventListener('input',e=>{s.profileDraft={...s.profileDraft,nickname:e.target.value};});
  document.querySelector('#account-signature')?.addEventListener('input',e=>{s.profileDraft={...s.profileDraft,signature:e.target.value};});
  document.querySelector('#account-avatar-upload')?.addEventListener('change',e=>this.uploadAvatar(e.target.files[0]));
  document.querySelector('#email-form [name=email]')?.addEventListener('input',e=>{s.auth.email=e.target.value;});
  document.querySelector('#code-form [name=code]')?.addEventListener('input',e=>{s.auth.code=e.target.value;});
  document.querySelector('#email-form')?.addEventListener('submit',e=>{e.preventDefault();this.call('request-code',{email:s.auth.email});});
  document.querySelector('#code-form')?.addEventListener('submit',e=>{e.preventDefault();this.call('verify',{email:s.auth.email,code:s.auth.code});});
  document.querySelector('#profile-form')?.addEventListener('submit',e=>{e.preventDefault();!s.avatarBusy&&this.call('profile',{...Object.fromEntries(new FormData(e.target)),avatar:s.profileDraft?.avatar||(s.account?.user||s.account?.guest_profile)?.avatar||'default'});});
 }
}
