// "hey Karu" wake word for the dashboard (the name is configurable -- see persona.py / ~/karu/data/
// persona.json -- and injected into every page as window.PERSONA; the defaults below only apply if that's
// somehow missing, e.g. this file loaded outside dash.html). Needs window.DASH from dash.html and chat.js
// (#chText/#chSend). Audio goes only to /voice/transcribe (local Whisper). Transcripts that aren't a wake match
// are dropped: never stored or logged (the optional "heard:" line just shows the last one for a few seconds).
// A successful wake match *is* logged -- just the alias word that matched, never audio or the rest of the
// sentence -- via /voice/wake-hit, to help tune wake_aliases/wake_exclude in persona.json.
(()=>{
// ---------------- tuning: edit these ----------------
const DEFAULT_PERSONA={name:"Karu",aliases:["Flick"],wake_first_words:["hey","hi","hello","ok","okay","a"],
 wake_first_words_fr:["he","eh","et","ey"],
 wake_aliases:["karu","karoo","caru","kuru","karou","carew","karo","kahroo","curu","flick","flic","flik","click","flicks"],
 wake_exclude:[],wake_fuzzy_distance:1};
const PERSONA=Object.assign({},DEFAULT_PERSONA,(typeof window!=="undefined"&&window.PERSONA)||{});
// what Whisper tends to "hear" in noise or silence (conversational filler -- distinct from the known-Whisper-
// hallucination blocklist the server checks in /voice/transcribe, see voice_filters.json; some phrases
// naturally appear in both, but this one decides "is this worth treating as a command", not "did Whisper
// fabricate this from silence")
const NOISE=["thank you","thank you so much","thank you very much","thanks","thanks for watching","thank you for watching",
 "you","bye","bye bye","goodbye","oh","uh","um","hmm","mm","okay","so","the end","subtitles by the amara org community",
 "merci","merci beaucoup","merci davoir regarde","sous titres realises par la communaute damara org","sous titrage st 501","au revoir","euh","ah"];
const VAD={frameMs:20,preMs:300,minSpeechMs:250,endSilenceMs:1000,earMaxMs:4000,cmdMaxMs:15000,minThr:0.006,floorMult:3};
const T={cmdWaitMs:6000,followMs:10000,speakTailMs:400,maxPerMin:20,heardMs:8000};

// ---------------- pure helpers (tested from Python via JavaScriptCore) ----------------
const norm=s=>String(s||"").normalize("NFKD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/[’`]/g,"'").replace(/[^a-z0-9' ]+/g," ").replace(/'/g,"").replace(/\s+/g," ").trim();
function isNoise(text){const t=String(text||"").trim();
 if(/^[\[(].*[\])]$/.test(t))return true;                    // [BLANK_AUDIO], (music), ...
 const n=norm(t);return !n||NOISE.includes(n)}
// small edit distance (Levenshtein) -- fuzzy-matches a slightly-misheard spelling of the wake word against the
// configured alias list, within persona.wake_fuzzy_distance (default 1: a single insertion/deletion/substitution).
function levenshtein(a,b){const m=a.length,n=b.length;if(!m)return n;if(!n)return m;
 let prev=new Array(n+1);for(let j=0;j<=n;j++)prev[j]=j;
 for(let i=1;i<=m;i++){const cur=[i];for(let j=1;j<=n;j++){
   cur[j]=a[i-1]===b[j-1]?prev[j-1]:1+Math.min(prev[j-1],prev[j],cur[j-1])}prev=cur}
 return prev[n]}
function closestOf(word,list,maxD){let best=null;
 for(const a of list){if(Math.abs(a.length-word.length)>maxD+2)continue;
  const d=levenshtein(word,a);if(best===null||d<best.d)best={word:a,d}}
 return best}
// true alias match: exact (or within wake_fuzzy_distance) against wake_aliases, UNLESS the word is at least as
// close to a wake_exclude entry (a name in the house that sounds like it) -- that always refuses, regardless of how the tolerance is tuned.
function wakeWordMatch(word,persona){persona=persona||PERSONA;const maxD=persona.wake_fuzzy_distance||0;
 const alias=closestOf(word,persona.wake_aliases||[],maxD);
 if(!alias||alias.d>maxD)return null;
 const excl=closestOf(word,persona.wake_exclude||[],maxD);
 if(excl&&excl.d<=maxD&&excl.d<=alias.d)return null;
 return {alias:alias.word,distance:alias.d}}
// the wake phrase must sit within the first 3 words: "hey karu ...", "um hey karu ..."
function wakeMatch(text,lang,persona){persona=persona||PERSONA;if(isNoise(text))return null;const w=norm(text).split(" ");
 const first=lang==="fr"?(persona.wake_first_words||[]).concat(persona.wake_first_words_fr||[]):(persona.wake_first_words||[]);
 for(let i=0;i<2;i++){if(!first.includes(w[i]))continue;const m=wakeWordMatch(w[i+1],persona);if(m)return {rest:w.slice(i+2).join(" "),alias:m.alias,distance:m.distance}}
 return null}
const rms=f=>{let s=0;for(let i=0;i<f.length;i++)s+=f[i]*f[i];return Math.sqrt(s/(f.length||1))};
// energy VAD with an adaptive noise floor; push() one frame at a time
function makeVad(o){o=Object.assign({},VAD,o||{});const preN=Math.round(o.preMs/o.frameMs);
 let floor=0.002,seg=null,pre=[],speech=0,sil=0;
 return {get active(){return !!seg},get floor(){return floor},
  reset(){seg=null;speech=0;sil=0},
  push(f,maxMs){const r=rms(f),sp=r>Math.max(floor*o.floorMult,o.minThr);
   if(!seg){floor+=(r<floor?0.2:0.005)*(r-floor);floor=Math.max(floor,0.0002);   // fast down, slow up
    pre.push(f);if(pre.length>preN)pre.shift();
    if(sp){seg=pre.slice();pre=[];speech=o.frameMs;sil=0;return "start"}return null}
   floor+=(r<floor?0.2:0.001)*(r-floor);   // keep adapting slowly, so steady noise (a fan) stops triggering
   seg.push(f);if(sp){speech+=o.frameMs;sil=0}else sil+=o.frameMs;
   if(sil>=o.endSilenceMs||seg.length*o.frameMs>=maxMs){const s=seg,ms=speech;seg=null;speech=0;sil=0;
    return ms>=o.minSpeechMs?{frames:s,speechMs:ms}:"drop"}
   return null}}}
// Float32 frames at inRate -> 16 kHz mono s16le (box-filter decimation)
function toPCM16(frames,inRate){let n=0;for(const f of frames)n+=f.length;const x=new Float32Array(n);n=0;for(const f of frames){x.set(f,n);n+=f.length}
 const r=inRate/16000,m=Math.floor(x.length/r),o=new Int16Array(m);
 for(let i=0;i<m;i++){const a=Math.floor(i*r),b=Math.min(x.length,Math.max(a+1,Math.floor((i+1)*r)));let s=0;for(let j=a;j<b;j++)s+=x[j];
  const v=Math.max(-1,Math.min(1,s/(b-a)));o[i]=v<0?v*32768:v*32767}
 return o}
// heard while Karu answers (thinks or speaks): -> {rest} to cut him off ("" = just stop; else the new command), or null.
// The microphone hears his own voice too, echo cancellation or not, so words that are mostly what he's saying right now
// (saying: the whole reply) are him, unless it's the name or a stop word he isn't saying himself.
const STOP_RE=/^(?:(?:ok|okay|no|oh|hey|please|karu|flick)\s+)*(?:stop(?:\s+(?:it|that|talking|there))?|be quiet|quiet|shut up|enough|that(?:s| is) enough|wait|hold on|cancel|never ?mind|shh+|silence|ok thanks|thanks thats (?:it|enough)|got it)(?:\s+(?:please|karu|now|then))*$/;
function bargeIn(text,saying,lang){const n=norm(text);if(!n||isNoise(text))return null;
 const said=new Set(norm(saying).split(" ")),ws=n.split(" "),echo=ws.filter(x=>said.has(x)).length/ws.length;
 const w=wakeMatch(text,lang||"en");
 if(w&&!(echo>=.6&&said.has(norm(w.alias||""))))return{rest:STOP_RE.test(norm(w.rest))?"":w.rest};   // (him saying his name)
 if(STOP_RE.test(n)&&!(echo>=.6&&ws.every(x=>said.has(x))))return{rest:""};
 return null}
// not over yet ("Oh, okay, and...", "um", "we need to walk Rex and probably"): Karu waits for the rest instead of
// answering half of it. As phone.py's unfinished() and the app's Recorder.unfinished()
const UNFINISHED=new Set(("and but or so because cause um uh er erm hmm like the a an to with of for then if when that which my our your his her "+
 "their is are was were i we you also plus maybe probably just well actually basically about from at in on").split(" "));
function unfinished(text){const t=String(text||"").trim();if(!t)return false;if(/(\.\.\.|…|,|-)$/.test(t))return true;if(/[?!]$/.test(t))return false;
 const w=t.toLowerCase().replace(/[^a-z' ]+/g," ").trim().split(/\s+/);return w.length>0&&UNFINISHED.has(w[w.length-1].replace(/'/g,""))}
window.wakeLib={wakeMatch,wakeWordMatch,levenshtein,isNoise,makeVad,toPCM16,bargeIn,unfinished,STOP_RE,PERSONA,NOISE};
if(!window.document||!window.DASH)return;

// ---------------- browser part ----------------
const Q=s=>document.querySelector(s),D=window.DASH,now=()=>Date.now();
const gv=k=>{try{return localStorage[k]||""}catch(e){return""}},sv=(k,v)=>{try{localStorage[k]=v}catch(e){}};
const tok=()=>gv("tok"),lang=()=>window.voiceLang?window.voiceLang():"en";
document.head.insertAdjacentHTML("beforeend",`<style>.chip.ear-off{opacity:.45}.chip.ear-wait{outline:2px solid var(--acc)}
.chip.ear-hot{background:var(--acc);color:var(--acc2)}#wheard{color:var(--mut);font-size:13px;max-width:42vw;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-height:1.2em}
#wheard b{color:var(--acc)}</style>`);
Q("#camchip").insertAdjacentHTML("beforebegin",'<button class="chip" id="earchip" aria-label="Wake word">👂</button>');
Q("#date").insertAdjacentHTML("afterend",'<div id="wheard"></div>');
Q("#set .row").insertAdjacentHTML("beforebegin",'<label class="hint" style="display:block;margin-top:10px"><input type="checkbox" id="wheardon"> Show what the wake word heard (for tuning)</label>');
const chip=Q("#earchip"),heardEl=Q("#wheard");
let on=gv("wake")!=="0",showHeard=gv("wakeHeard")!=="0",heardT=0;
Q("#wheardon").checked=showHeard;Q("#wheardon").onchange=e=>{showHeard=e.target.checked;sv("wakeHeard",showHeard?"1":"0");if(!showHeard)heardEl.textContent=""};
function heard(t,isWake){if(!showHeard)return;heardEl.innerHTML="";const s=document.createElement("span");s.textContent="heard: "+t;
 if(isWake){const b=document.createElement("b");b.textContent=" ✓";s.appendChild(b)}heardEl.appendChild(s);clearTimeout(heardT);heardT=setTimeout(()=>heardEl.textContent="",T.heardMs)}

let held="",holds=0,lastSaid="";
const BYE=/\b(?:thanks|thank you|bye|goodbye|good night|that'?s all|that is all|that'?s it|see you|later|never ?mind|nothing)\b[.!]*$/i;   // the start of a sentence that wasn't over: sent with the rest (twice at most), or alone after the follow window
let ctx=null,stream=null,node=null,vad=null,mode="ear",cmdUntil=0,followUntil=0,sentAt=0,lastSpk=0,segMode="ear",inflight=false,reqs=[],ducked=false;
const chatBusy=()=>{const b=Q("#chSend");return !!b&&b.textContent.trim()==="■"};
const speakingNow=()=>D.speaking||!!(window.speechSynthesis&&speechSynthesis.speaking);
function duck(v){if(v!==ducked){ducked=v;D.duck(v)}}
function setMode(m){mode=m;if(m==="ear"){duck(false)}paint()}
function paint(){chip.classList.toggle("ear-off",!on);chip.classList.toggle("ear-hot",on&&!!vad&&vad.active);
 chip.classList.toggle("ear-wait",on&&(mode==="cmd"||mode==="follow"));chip.textContent=on?"👂":"👂 off"}

async function startMic(){if(ctx||!on)return;
 if(!window.isSecureContext||!navigator.mediaDevices){heard("(the microphone needs the https address)");return}
 try{ctx=new (window.AudioContext||window.webkitAudioContext)();
  stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
  const src=ctx.createMediaStreamSource(stream),fl=Math.round(ctx.sampleRate*VAD.frameMs/1000);vad=makeVad();
  if(ctx.audioWorklet){
   const code=`class W extends AudioWorkletProcessor{constructor(o){super();this.n=o.processorOptions.n;this.b=new Float32Array(this.n);this.i=0}
    process(inp){const c=inp[0]&&inp[0][0];if(c)for(let k=0;k<c.length;k++){this.b[this.i++]=c[k];if(this.i===this.n){this.port.postMessage(this.b);this.b=new Float32Array(this.n);this.i=0}}return true}}
    registerProcessor("wake-tap",W)`;
   const url=URL.createObjectURL(new Blob([code],{type:"application/javascript"}));await ctx.audioWorklet.addModule(url);URL.revokeObjectURL(url);
   node=new AudioWorkletNode(ctx,"wake-tap",{processorOptions:{n:fl},numberOfInputs:1,numberOfOutputs:0});node.port.onmessage=e=>frame(e.data);
   src.connect(node);
  }else{   // old browsers: ScriptProcessor, re-chunked into 20 ms frames
   node=ctx.createScriptProcessor(4096,1,1);let b=new Float32Array(fl),i=0;
   node.onaudioprocess=e=>{const c=e.inputBuffer.getChannelData(0);for(let k=0;k<c.length;k++){b[i++]=c[k];if(i===fl){frame(b);b=new Float32Array(fl);i=0}}};
   src.connect(node);node.connect(ctx.destination)}
  await ctx.resume();paint();
 }catch(e){stopMic();heard(e.name==="NotAllowedError"?"(microphone permission denied)":"(microphone unavailable)")}}
function stopMic(){try{stream&&stream.getTracks().forEach(t=>t.stop())}catch(e){}try{ctx&&ctx.close()}catch(e){}ctx=stream=node=vad=null;setMode("ear")}

// Karu answering (thinking it over or speaking, not his "Yes?" after the wake word): what's heard can only cut him off
const answering=()=>mode!=="cmd"&&(mode==="reply"||chatBusy()||speakingNow());
function gated(){if(speakingNow())lastSpk=now();
 if(!on||D.recording||(window.karuCall&&window.karuCall.active))return true;   // (on a call, call.js has the microphone)
 return !answering()&&now()-lastSpk<T.speakTailMs}
function frame(f){if(!vad)return;
 if(gated()){if(vad.active){vad.reset();paint()}return}
 if(mode==="cmd"&&!vad.active&&now()>cmdUntil){setMode("ear");return}       // nobody answered the greeting
 if(mode==="follow"&&!vad.active&&now()>followUntil){if(held){const h=held;held="";holds=0;command(h,true)}else setMode("ear")}
 const ev=vad.push(f,mode==="ear"||answering()?VAD.earMaxMs:VAD.cmdMaxMs);
 if(ev==="start"){segMode=answering()?"barge":mode;if(segMode!=="ear"&&segMode!=="barge")duck(true);paint();return}
 if(!ev)return;paint();
 if(ev==="drop"){if(segMode!=="ear"&&segMode!=="barge"&&mode!=="cmd")duck(false);return}
 if(segMode!=="ear"&&segMode!=="barge"&&window.karuAck)window.karuAck();   // a command or a follow-up just ended: "got it", before Whisper
 send(ev.frames,segMode)}

// fire-and-forget: which alias word matched and at what edit distance (for tuning wake_aliases/wake_exclude in
// persona.json) -- never the rest of the sentence, never audio.
function logWakeHit(alias,distance){try{fetch("/voice/wake-hit",{method:"POST",headers:{"Content-Type":"application/json","X-Token":tok()},
 body:JSON.stringify({alias,distance})}).catch(()=>{})}catch(e){}}

async function send(frames,m){
 if(inflight)return;                                                      // one request at a time; drop the rest
 if(m==="ear"||m==="barge"){const t=now();reqs=reqs.filter(x=>t-x<60000);if(reqs.length>=T.maxPerMin)return;reqs.push(t)}
 inflight=true;let text=null;
 try{const r=await fetch("/voice/transcribe?language="+encodeURIComponent(lang()),{method:"POST",headers:{"X-Token":tok()},body:toPCM16(frames,ctx.sampleRate).buffer});
  if(r.status===401)heard("(token missing or rejected)");else if(r.ok)text=((await r.json()).text||"").trim()}
 catch(e){}finally{inflight=false}
 if(text==null){if(m!=="ear"&&m!=="barge")setMode("ear");return}
 if(m==="barge"){const b=bargeIn(text,window.piperText?window.piperText():"",lang());
  if(!b){heard(text);return}                                             // his own voice, or not for him
  heard(text,true);hush();
  if(b.rest)setTimeout(()=>command(b.rest),250);                         // "hey Karu, play jazz": that, once he's quiet
  else{followUntil=now()+T.followMs;setMode("follow")}                  // "stop": quiet, and listening without the wake word
  return}
 const w=wakeMatch(text,lang());
 if(w){heard(text,true);logWakeHit(w.alias,w.distance);return wake(w.rest)}
 if(m==="ear"||isNoise(text)){heard(text);if(m==="cmd")setMode("ear");else if(m==="follow"&&now()>followUntil)setMode("ear");else if(m!=="ear")duck(false);return}
 heard(text,true);command(text)}                                          // command after the greeting, or a follow-up

// cut him off: his voice and the reply still being written (chat.js), and no "speaking" tail before listening again
function hush(){if(window.chatStop)window.chatStop();else if(window.piperStop)window.piperStop();try{speechSynthesis.cancel()}catch(e){}
 lastSpk=0;D.touch()}
window.karuHush=hush;
async function wake(rest){D.wake();D.excite(3000);duck(true);   // D.wake() exits sleep mode too, so the wake word still lights the screen back up
 if(rest.split(" ").filter(Boolean).length>=2){if(window.karuAck)window.karuAck();return command(rest)}
 const ppl=D.people(),name=ppl.length===1?String(ppl[0]).split(" ")[0]:"";
 mode="cmd";cmdUntil=Infinity;paint();
 try{if(window.piperSpeak)await window.piperSpeak(name?`Yes, ${name}?`:"Yes?")}catch(e){}
 lastSpk=now();cmdUntil=now()+T.speakTailMs+T.cmdWaitMs;paint()}

function command(text,whole){const ta=Q("#chText"),b=Q("#chSend");
 text=(held?held+" ":"")+text;held="";
 if(!whole&&holds<2&&unfinished(text)){held=text;holds++;heard(text+" …",true);followUntil=now()+5000;setMode("follow");return}   // listen on
 holds=0;lastSaid=text;
 if(!ta||!b||chatBusy()){setMode("ear");return}
 D.touch();ta.value=text;window.voiceTurn=true;b.click();
 sentAt=now();duck(false);setMode("reply")}
// once the reply has been written and spoken, listen for a follow-up without the wake word
setInterval(()=>{if(mode!=="reply")return;if(speakingNow())lastSpk=now();
 if(!chatBusy()&&!speakingNow()&&now()-lastSpk>T.speakTailMs&&now()-sentAt>800){
  if(BYE.test(lastSaid.trim())){setMode("ear");return}   // "thanks, bye": the conversation's over
  followUntil=now()+T.followMs;setMode("follow")}},200);

chip.onclick=()=>{on=!on;sv("wake",on?"1":"0");if(on){if(Q("#start").classList.contains("gone"))startMic()}else stopMic();paint()};
Q("#startbtn").addEventListener("click",()=>{if(on)startMic()});
paint();
})();
