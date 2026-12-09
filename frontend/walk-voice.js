export function voiceControl(lang){
 const label=lang==='zh'?'语音输入':'Voice input';
 return `<div class="walk-voice"><button type="button" class="walk-mic" data-walk-mic aria-label="${label}" aria-pressed="false" title="${label}"><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6"/></svg></button><span class="walk-voice-status" role="status" aria-live="polite"></span></div>`;
}

const copy={
 zh:{start:'语音输入',stop:'结束录音',starting:'正在打开麦克风…',listening:'正在聆听…',ending:'正在转写…',ready:'请核对文字，再发送。',unsupported:'当前浏览器无法语音识别，可以键入或使用系统键盘听写。',denied:'麦克风权限不可用，可以继续键入。',empty:'没听清楚。请再说一次，或直接键入。',error:'暂时无法转写，可以继续键入。'},
 en:{start:'Voice input',stop:'Stop recording',starting:'Opening the microphone…',listening:'Listening…',ending:'Transcribing…',ready:'Review the transcript, then send it.',unsupported:'Voice recognition is unavailable here. You can type or use keyboard dictation.',denied:'Microphone access is unavailable. You can still type.',empty:'No speech was recognized. Try again or type.',error:'Could not transcribe the audio. You can still type.'}
};

export class WalkVoice {
 constructor(){
  this.status='';
  document.addEventListener('visibilitychange',()=>{if(document.hidden)this.reset();});
  window.addEventListener('pagehide',()=>this.reset());
 }
 bind(root,lang,walkId){
  const button=root.querySelector('[data-walk-mic]'),field=button?.form?.querySelector('textarea,input');
  const key=field?walkId+':'+field.id+':'+lang:null;
  if(key!==this.key)this.reset();
  this.key=key;this.button=button;this.field=field;this.words=copy[lang]||copy.en;
  this.locale=lang==='zh'?'zh-CN':'en-US';
  if(!field)return;
  button.onclick=()=>this.recognition?this.stop():this.start();
  if(this.form!==button.form){
   this.form=button.form;
   this.form.addEventListener('submit',()=>this.reset(),{capture:true});
  }
  this.paint();
 }
 paint(){
  if(!this.button)return;
  const label=this.recognition?this.words.stop:this.words.start;
  this.button.disabled=!!this.field?.disabled;
  this.button.setAttribute('aria-pressed',String(!!this.recognition));
  this.button.setAttribute('aria-label',label);
  this.button.title=label;
  this.button.parentElement.querySelector('.walk-voice-status').textContent=this.words[this.status]||'';
 }
 reset(){
  const old=this.recognition;
  this.recognition=null;this.status='';clearTimeout(this.timeout);
  if(old)try{old.abort();}catch{/* The browser already released the microphone. */}
  this.paint();
 }
 stop(){
  if(!this.recognition||this.status==='ending')return;
  this.status='ending';this.paint();
  try{this.recognition.stop();}catch{this.finish('error');}
 }
 finish(status){
  this.recognition=null;this.status=status;clearTimeout(this.timeout);this.paint();
 }
 start(){
  const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!Recognition||!window.isSecureContext){this.finish('unsupported');return;}
  const recognition=new Recognition(),draft=this.field.value.trimEnd();
  let transcript='';
  this.recognition=recognition;this.status='starting';this.paint();
  recognition.lang=this.locale;recognition.continuous=false;recognition.interimResults=false;
  recognition.onstart=()=>{if(this.recognition===recognition){this.status='listening';this.paint();}};
  recognition.onresult=event=>{
   if(this.recognition!==recognition||!this.field?.isConnected)return;
   transcript=Array.from(event.results).filter(r=>r.isFinal).map(r=>r[0].transcript.trim()).filter(Boolean).join(' ');
   if(!transcript)return;
   this.field.value=[draft,transcript].filter(Boolean).join(' ');
   this.field.dispatchEvent(new Event('input',{bubbles:true}));
  };
  recognition.onerror=event=>{
   if(this.recognition!==recognition)return;
   this.finish(['not-allowed','service-not-allowed','audio-capture'].includes(event.error)?'denied':event.error==='no-speech'?'empty':'error');
  };
  recognition.onend=()=>{if(this.recognition===recognition)this.finish(transcript?'ready':'empty');};
  try{recognition.start();this.timeout=setTimeout(()=>this.stop(),25000);}catch{this.finish('error');}
 }
}
