(()=>{
const Q=s=>document.querySelector(s);
const tk=()=>{try{return localStorage.tok||""}catch(e){return""}};
// voice command language, shared by the 🎙 button and the dashboard wake word. "auto" is not offered:
// the Whisper container is started with --language en and rejects "auto" per request.
window.voiceLang=()=>{try{return localStorage.voiceLang||"en"}catch(e){return"en"}};
(()=>{const row=Q("#set .row")||Q("#dlg .row");if(!row||Q("#vlang"))return;
 row.insertAdjacentHTML("beforebegin",'<label class="hint" style="display:block;margin-top:10px">Voice command language <select id="vlang" style="width:auto;margin-left:6px"><option value="en">English</option><option value="fr">Français</option></select></label>');
 const s=Q("#vlang");s.value=window.voiceLang();s.onchange=e=>{try{localStorage.voiceLang=e.target.value}catch(x){}}})();
function note(t){let e=Q("#vToast");if(!e){e=document.createElement("div");e.id="vToast";
 e.style.cssText="position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:var(--tx);color:var(--bg);padding:10px 16px;border-radius:12px;font-size:14px;max-width:88vw;z-index:60;transition:opacity .2s;opacity:0;pointer-events:none";
 document.body.appendChild(e)}e.textContent=t;e.style.opacity=1;clearTimeout(note.t);note.t=setTimeout(()=>e.style.opacity=0,3800)}

// ---- "got it": the moment Karu stops listening, before he's understood anything (two soft falling notes) ----
let ackCtx=null;
window.karuAck=()=>{try{ackCtx=ackCtx||new (window.AudioContext||window.webkitAudioContext)();const c=ackCtx,t=c.currentTime+.01;
 if(c.state==="suspended")c.resume();
 [[880,0],[660,.08]].forEach(([f,d])=>{const o=c.createOscillator(),g=c.createGain();o.type="sine";o.frequency.value=f;
  g.gain.setValueAtTime(0,t+d);g.gain.linearRampToValueAtTime(.09,t+d+.012);g.gain.exponentialRampToValueAtTime(.0005,t+d+.13);
  o.connect(g).connect(c.destination);o.start(t+d);o.stop(t+d+.14)})}catch(e){}};

// ---- speech out (Piper) ----
let gen=0,audio=null,noted=-1,saying=null;
window.piperText=()=>saying?saying.text:"";   // the whole reply he's saying now (wake.js tells his own voice from yours)
let ended=null;   // the clip playing now: its play() promise, settled by a stop too (pause() fires no "ended")
window.piperStop=()=>{gen++;if(audio){try{audio.pause()}catch(e){}audio=null}if(ended){const e=ended;ended=null;e()}};
window.piperAudio=()=>audio;   // the clip playing now (the dashboard's bear moves his mouth with it, karu.js)
async function wav(t,g){try{const r=await fetch("/voice/speak",{method:"POST",headers:{"Content-Type":"application/json","X-Token":tk()},body:JSON.stringify({text:t})});
 if(!r.ok)return null;
 const n=r.headers.get("X-Voice-Note");   // e.g. no French voice installed: say so once per reply, under the chat bubble
 if(n&&noted!==g){noted=g;window.chatNote?window.chatNote(n):note(n)}
 return URL.createObjectURL(await r.blob())}catch(e){return null}}
function play(url,g){return new Promise(res=>{if(g!==gen){res();return}const a=new Audio(url);audio=a;
 const done=()=>{if(ended===done)ended=null;URL.revokeObjectURL(url);res()};ended=done;
 a.onended=a.onerror=done;a.play().catch(done)})}
// a reply still being written (chat.js adds to it as it streams in): piperSpeak says each sentence once it's complete
window.piperLive=()=>{const s={text:"",ended:false,w:null,add(t){s.text+=t;if(s.w)s.w()},end(){s.ended=true;if(s.w)s.w()}};return s};
const END=/[.!?…]+["')\]]*\s+|\n+/g,DONE={};
function tidy(t){return t.replace(/https?:\/\/\S+/g,"link").replace(/[*_`#>]/g,"").replace(/\s+/g," ").trim()}
function say(t,g){return new Promise(res=>{try{speechSynthesis.cancel();const u=new SpeechSynthesisUtterance(t.slice(0,800));
 u.onend=u.onerror=()=>res();speechSynthesis.speak(u);const w=setInterval(()=>{if(g!==gen){speechSynthesis.cancel();clearInterval(w);res()}},200)}catch(e){res()}})}
// text: a string, or piperLive() while the reply is still coming. The first sentence goes to Piper alone, as soon as
// it's there; after that whole sentences up to ~200 characters at a time, the next fetched while this one plays.
window.piperSpeak=async text=>{window.piperStop();const g=gen;
 const src=typeof text==="string"?(()=>{const s=window.piperLive();s.add(text);s.end();return s})():text;saying=src;
 let pos=0,first=true;
 async function take(){for(;;){if(g!==gen)return null;
  let cut=-1;END.lastIndex=pos;let m;while((m=END.exec(src.text))){if(!first&&cut>pos&&m.index+m[0].length-pos>200)break;cut=m.index+m[0].length;if(first)break}
  if(cut>pos){const p=tidy(src.text.slice(pos,cut));pos=cut;first=false;if(p)return p;continue}
  if(src.ended){const p=tidy(src.text.slice(pos));pos=src.text.length;return p||null}
  await new Promise(r=>src.w=r)}}
 const fetchNext=()=>take().then(p=>p===null?DONE:wav(p,g).then(u=>u||p));   // a URL, or the words if Piper failed
 let next=fetchNext();
 for(;;){const cur=await next;if(g!==gen||cur===DONE)return;
  next=fetchNext();
  if(cur.startsWith("blob:"))await play(cur,g);else await say(cur,g)}};

// ---- speech in (Whisper) ----
let rec=null,stream=null,chunks=[],timer=null;
function mic(state){const b=Q("#chMic");if(!b)return;b.textContent=state==="rec"?"⏹":state==="busy"?"…":"🎙";b.classList.toggle("on",state==="rec");b.disabled=state==="busy"}
async function toPCM(blob){const ac=new (window.AudioContext||window.webkitAudioContext)();
 const dec=await ac.decodeAudioData(await blob.arrayBuffer());ac.close();
 const off=new OfflineAudioContext(1,Math.max(1,Math.ceil(dec.duration*16000)),16000);
 const s=off.createBufferSource();s.buffer=dec;s.connect(off.destination);s.start();
 const f=(await off.startRendering()).getChannelData(0);const pcm=new Int16Array(f.length);
 for(let i=0;i<f.length;i++){const v=Math.max(-1,Math.min(1,f[i]));pcm[i]=v<0?v*32768:v*32767}
 return pcm.buffer}
window.micToggle=async()=>{
 if(rec){clearTimeout(timer);rec.stop();return}
 if(!window.isSecureContext||!navigator.mediaDevices){note("The microphone needs the https:// address");return}
 if(!tk()){Q("#dlg").showModal();return}
 window.piperStop();
 try{stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}})}catch(e){note("Microphone permission was denied");return}
 chunks=[];const mt=MediaRecorder.isTypeSupported("audio/webm;codecs=opus")?"audio/webm;codecs=opus":"";
 rec=new MediaRecorder(stream,mt?{mimeType:mt}:{});
 rec.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
 rec.onstop=async()=>{stream.getTracks().forEach(t=>t.stop());const blob=new Blob(chunks,{type:rec.mimeType});rec=null;mic("busy");window.karuAck();
  try{const pcm=await toPCM(blob);
   const r=await fetch("/voice/transcribe?language="+encodeURIComponent(window.voiceLang()),{method:"POST",headers:{"X-Token":tk()},body:pcm});
   if(r.status===401){try{delete localStorage.tok}catch(e){}Q("#dlg").showModal();throw new Error("token rejected")}
   if(!r.ok)throw new Error("server "+r.status);
   const t=((await r.json()).text||"").trim();
   if(!t){note("Didn't catch that. Try again.")}
   else{const ta=Q("#chText");if(ta){ta.value=t;window.voiceTurn=true;Q("#chSend").click()}}
  }catch(e){note("Voice problem: "+e.message)}
  mic("idle")};
 rec.start();mic("rec");timer=setTimeout(()=>{if(rec)rec.stop()},60000)};
})();
