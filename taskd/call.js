// Call mode on the dashboard: one open line to Karu (/call, see call.py), like a phone call. The microphone streams
// the whole time (the browser's echo cancellation takes his own voice out, mostly; the server tells the rest apart),
// a simple voice detector says when someone speaks, and his voice streams back and plays as it comes. No wake word
// and no taps between turns. The 📞 chip starts and ends it; a tap on Karu stops him talking. Needs chat.js
// (window.chatCall) and dash.html (window.DASH); wake.js stands aside while a call is on (window.karuCall.active).
(()=>{
const Q=s=>document.querySelector(s);
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
const lang=()=>window.voiceLang?window.voiceLang():"en";
const D=window.DASH;
let ws=null,ctx=null,stream=null,node=null,active=false,outRate=22050,nextAt=0,sources=[],playing=false,bubble=null,ended=null;
window.karuCall={get active(){return active},start,end,stop:()=>hush(true)};

// ---- the chip ----
const anchor=Q("#earchip")||Q("#camchip");
if(anchor)anchor.insertAdjacentHTML("beforebegin",'<button class="chip" id="callchip" aria-label="Call Karu" title="Talk with Karu freely: no wake word, no taps">📞</button>');
const chip=Q("#callchip");
function paint(s){if(!chip)return;chip.textContent=active?(s==="connecting"?"📞 …":"📞 end"):"📞";chip.classList.toggle("ear-hot",active)}
if(chip)chip.onclick=()=>active?end():start();

// ---- voice detector: loudness over an adaptive floor, on after 60 ms, off after 300 ms ----
let floor=0.002,onFor=0,offFor=0,voiceOn=false;
function detect(f){let s=0;for(let i=0;i<f.length;i++)s+=f[i]*f[i];const r=Math.sqrt(s/f.length),sp=r>Math.max(floor*3,0.008);
 if(!voiceOn)floor+=(r<floor?0.2:0.004)*(r-floor);floor=Math.max(floor,0.0002);
 if(sp){onFor+=20;offFor=0}else{offFor+=20;onFor=0}
 if(!voiceOn&&onFor>=60)return set(true);if(voiceOn&&offFor>=300)return set(false)}
function set(v){voiceOn=v;send({type:"vad",on:v});if(v&&playing)duck(true);if(!v)duck(false)}

function send(m){try{if(ws&&ws.readyState===1)ws.send(typeof m==="string"||m instanceof ArrayBuffer?m:JSON.stringify(m))}catch(e){}}

async function start(){
 if(active)return;
 if(!window.isSecureContext||!navigator.mediaDevices){alert("The microphone needs the https address");return}
 if(!tok()){const d=Q("#dlg");if(d)d.showModal();return}
 if(window.chatStop)window.chatStop();
 active=true;paint("connecting");D&&D.call&&D.call("thinking");
 let conv="";try{conv=window.chatCall?await window.chatCall.conv():""}catch(e){}
 try{
  ctx=new (window.AudioContext||window.webkitAudioContext)();
  stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
  const src=ctx.createMediaStreamSource(stream),fl=Math.round(ctx.sampleRate*0.02);
  const code=`class C extends AudioWorkletProcessor{constructor(o){super();this.n=o.processorOptions.n;this.b=new Float32Array(this.n);this.i=0}
   process(inp){const c=inp[0]&&inp[0][0];if(c)for(let k=0;k<c.length;k++){this.b[this.i++]=c[k];if(this.i===this.n){this.port.postMessage(this.b);this.b=new Float32Array(this.n);this.i=0}}return true}}
   registerProcessor("call-tap",C)`;
  const url=URL.createObjectURL(new Blob([code],{type:"application/javascript"}));await ctx.audioWorklet.addModule(url);URL.revokeObjectURL(url);
  node=new AudioWorkletNode(ctx,"call-tap",{processorOptions:{n:fl},numberOfInputs:1,numberOfOutputs:0});
  node.port.onmessage=e=>{if(!ws||ws.readyState!==1)return;detect(e.data);send(window.wakeLib.toPCM16([e.data],ctx.sampleRate).buffer)};
  src.connect(node);await ctx.resume();
 }catch(e){finish("No microphone: "+(e.name||e));return}
 ws=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+"/call");ws.binaryType="arraybuffer";
 ws.onopen=()=>send({type:"start",token:tok(),client:"dash",conv,lang:lang()});
 ws.onmessage=e=>typeof e.data==="string"?message(JSON.parse(e.data)):voice(e.data);
 ws.onclose=()=>finish(ended);ws.onerror=()=>{};
 watch=setInterval(drained,100)}
let watch=0;

function message(d){
 if(d.type==="state"){paint(d.state);D&&D.call&&D.call(d.state);if(d.state==="listening")bubble=null}
 else if(d.type==="audio")outRate=d.rate||22050;
 else if(d.type==="partial")note(d.text);
 else if(d.type==="heard"){note("");if(window.chatCall)window.chatCall.add("user",d.text);bubble=null}
 else if(d.type==="say"){if(!window.chatCall)return;if(!bubble)bubble=window.chatCall.add("assistant",d.text);else window.chatCall.set(bubble,bubble.dataset.t+" "+d.text);
  bubble.dataset.t=bubble.dataset.t?bubble.dataset.t+" "+d.text:d.text}
 else if(d.type==="flush")hush(false);
 else if(d.type==="bye"){ended=d.why==="quiet"?"Call ended: nobody said anything for a while":"Call ended";
  const wait=()=>{if(playing&&ctx&&ctx.currentTime<nextAt)setTimeout(wait,200);else end()};setTimeout(wait,300)}}

// ---- his voice: each chunk scheduled right after the last ----
let gain=null;
function voice(buf){if(!ctx)return;const a=new Int16Array(buf),f=new Float32Array(a.length);let s=0;
 for(let i=0;i<a.length;i++){f[i]=a[i]/32768;s+=f[i]*f[i]}
 const b=ctx.createBuffer(1,f.length,outRate);b.copyToChannel(f,0);
 if(!gain){gain=ctx.createGain();gain.connect(ctx.destination)}
 const n=ctx.createBufferSource();n.buffer=b;n.connect(gain);const at=Math.max(ctx.currentTime+0.05,nextAt);n.start(at);nextAt=at+b.duration;
 sources.push(n);n.onended=()=>{sources=sources.filter(x=>x!==n)};playing=true;
 const lv=Math.min(1,Math.sqrt(s/Math.max(1,f.length))*5.5);setTimeout(()=>{if(window.Karu&&playing)window.Karu.voice(lv)},Math.max(0,(at-ctx.currentTime)*1000))}
function drained(){if(playing&&ctx&&ctx.currentTime>=nextAt){playing=false;send({type:"played"});if(window.Karu)window.Karu.voice(0)}
 else if(playing&&window.Karu)window.Karu.voice(.35+.3*Math.random())}   // (his mouth between chunk levels)
function duck(v){if(gain)gain.gain.value=v?0.3:1}
// he stops: the voice not yet played goes, and the server's told when it's us who stopped him
function hush(tell){sources.forEach(n=>{try{n.stop()}catch(e){}});sources=[];nextAt=0;playing=false;duck(false);if(window.Karu)window.Karu.voice(0);
 if(tell)send({type:"stop"})}

function note(t){let e=Q("#callnote");if(!e){e=document.createElement("div");e.id="callnote";
 e.style.cssText="position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:var(--tx);color:var(--bg);padding:10px 16px;border-radius:12px;font-size:15px;max-width:80vw;z-index:60;pointer-events:none";
 document.body.appendChild(e)}e.textContent=t;e.style.display=t?"block":"none"}

function end(){send({type:"end"});try{ws&&ws.close()}catch(e){}finish(ended)}
function finish(why){if(!active)return;active=false;clearInterval(watch);hush(false);
 try{stream&&stream.getTracks().forEach(t=>t.stop())}catch(e){}try{ctx&&ctx.close()}catch(e){}
 ws=ctx=stream=node=gain=null;voiceOn=false;onFor=offFor=0;bubble=null;paint();D&&D.call&&D.call("");note(why||"");if(why)setTimeout(()=>note(""),4000);ended=null}
})();
