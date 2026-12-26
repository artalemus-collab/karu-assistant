// The dashboard camera, minus the pixels (dash.html supplies getUserMedia, the <video>, the chip and motion sampling).
//
// window.DashCam(io) — three modes, stored in localStorage ("camMode") and settable with ?cam=auto|on|off:
//   auto (default)  follows the server's camera request (camera_wanted, incl. "until"). It is applied on page load,
//                   on every inbox poll and on every camera event, so a reloaded page resumes at once.
//                   A tap on the 🎥 chip makes a temporary manual hold (on or off) that ends after 15 minutes,
//                   or as soon as a NEW automation camera request arrives, whichever is first. Not kept across reloads.
//   on              always watching; server requests (on or off) are ignored.
//   off             hard off: nothing starts the camera, not even force:true requests. The chip flips on <-> off.
// Every change is reported to the server as camera_state {on, mode, source, reason, hold, page}; reason is one of
// schedule | manual | blocked | reload | error | mode on | mode off.
// The page also tells the server its code version (inbox poll ?v=...); the server answers reload_needed when it is old.
//
// window.MotionGate({sustainMs, gapMs}) turns per-sample "moving or not" into rare motion events:
//   an event only after sustainMs of continuous motion, and at most one per gapMs.
(()=>{
const MODES=["auto","on","off"];
const normMode=m=>m==="managed"?"auto":m==="always"?"on":MODES.includes(m)?m:null;   // old names still work
window.DashCam=function(io){
 const HOLD_MS=io.holdMs||15*60*1000,RETRY_MS=io.retryMs||30000;
 let mode=normMode(io.store.get("camMode"))||(io.store.get("cam")==="0"?"off":"auto");
 let server={on:false,until:null,label:null,next:null,setAt:null,force:false};
 let hold=null;                                   // {on, until} — auto mode only, never stored
 let started=false,on=false,busy=false,stream=null,failAt=0,failWhy=null,reason="reload",source="mode",reloadNeeded=false,lastReport=-1e18,heard=0;
 const now=()=>io.now();
 function holdLeft(t){return hold?Math.max(0,hold.until-t):0}
 function want(t){
  if(hold&&t>=hold.until)hold=null;
  if(mode==="on")return {on:true,source:"mode",why:"mode on"};
  if(mode==="off")return {on:false,source:"mode",why:"mode off"};
  if(hold)return {on:hold.on,source:"hold",why:"manual"};
  return {on:server.on&&(server.until==null||t<server.until),source:"server",why:"schedule"}}
 function label(t){
  const w=want(t);
  if(w.on&&!on&&failWhy==="blocked")return "blocked: allow the camera in the browser";
  if(w.on&&!on&&failWhy==="error")return "no camera found";
  if(mode==="on")return "on (manual)";
  if(mode==="off")return "off (manual)";
  if(hold)return `manual hold, auto resumes in ${Math.max(1,Math.ceil(holdLeft(t)/60000))} min`;
  if(w.on)return "auto: watching"+(server.label?" until "+server.label:"");
  return "auto: idle"+(server.next?", next "+server.next:"")}
 function holdInfo(t){return hold?{on:hold.on,remaining_s:Math.round(holdLeft(t)/1000)}:null}
 function view(t){t=t??now();const w=want(t);
  return {on,mode,label:(reloadNeeded?"reload needed · ":"")+label(t),blocked:failWhy==="blocked"&&w.on&&!on,
          hold:holdInfo(t),reason,source,reloadNeeded,started}}
 function changed(){if(io.onChange)io.onChange(view())}
 function report(){const t=now();lastReport=t;
  io.post({type:"camera_state",on,mode,source,reason,hold:holdInfo(t),page:io.version||null})}
 function stop(why){
  if(stream&&stream.getTracks)stream.getTracks().forEach(k=>k.stop());   // fully off: every track stopped
  stream=null;if(io.detach)io.detach();
  on=false;reason=why;report();changed()}
 async function start(w){
  busy=true;let s=null;
  try{s=await io.getUserMedia();stream=s;if(io.attach)await io.attach(s);on=true;failAt=0;failWhy=null;reason=w.why}
  catch(e){if(s&&s.getTracks)s.getTracks().forEach(k=>k.stop());stream=null;on=false;failAt=now();
   failWhy=e&&e.name==="NotAllowedError"?"blocked":"error";reason=failWhy}
  finally{busy=false}
  report();changed();
  const w2=want(now());if(on&&!w2.on)stop(w2.why)}   // told to stop while it was starting
 function apply(){
  if(!started)return;
  const t=now(),w=want(t);source=w.source;
  if(w.on&&!on){if(!busy&&(!failAt||t-failAt>=RETRY_MS))start(w)}
  else if(!w.on&&on)stop(w.why);
  else if(!w.on&&!on&&!busy&&reason!==w.why){reason=w.why;report()}   // still off, but for a new reason (e.g. mode off)
  changed()}
 function fromServer(p){   // a camera request: from an inbox event, the inbox poll or /dash/state
  if(!p)return;
  heard++;
  const t=now(),u=p.until?Date.parse(p.until):NaN;
  const setAt=p.req??p.set_at??null,isNew=setAt!=null&&setAt!==server.setAt;   // req: the request's id
  server={on:p.on===true&&(!isFinite(u)||u>t),until:isFinite(u)?u:null,label:typeof p.until_label==="string"?p.until_label:null,
          next:typeof p.next_label==="string"?p.next_label:null,setAt:setAt??server.setAt,force:p.force===true};
  if(isNew&&hold)hold=null;                      // the next automation request ends a manual hold (force or not)
  if(isNew&&p.force===true)failAt=0;             // and a forced one retries a failed camera at once
  apply()}
 const api={
  get mode(){return mode},get on(){return on},get started(){return started},
  setMode(m){const n=normMode(m);if(!n)return false;mode=n;io.store.set("camMode",n);hold=null;failAt=0;apply();if(started)report();return true},
  tap(){   // the 🎥 chip
   const t=now();
   if(mode!=="auto"){api.setMode(mode==="on"?"off":"on");return view(t)}
   const next=!on;hold=null;
   if(want(t).on!==next)hold={on:next,until:t+HOLD_MS};   // no hold needed when it just agrees with the server
   failAt=0;apply();report();return view(t)},
  begin(){started=true;reason="reload";on=false;report();return api.sync()},   // page Start / autostart
  async sync(){const h=heard;   // a reply that arrives after a newer request (inbox event/poll) is dropped
   try{const d=await io.getJSON("/dash/state");if(d&&heard===h)fromServer(d.camera_wanted)}catch(e){}apply()},
  server:fromServer,
  fromInbox(d){if(!d)return;if("reload_needed" in d)reloadNeeded=!!d.reload_needed;if(d.camera)fromServer(d.camera);else changed()},
  tick(){apply();if(started&&now()-lastReport>=30000)report()},   // every second: holds and "until" expire; report every 30 s
  report,view,
  get stream(){return stream}};
 return api};
window.DashCam.normMode=normMode;
window.MotionGate=function(o){o=o||{};const sustain=o.sustainMs||1500,gap=o.gapMs||10000,grace=o.graceMs||500;
 let start=null,lastAbove=-1e15,lastSent=-1e15;
 return {
  // one camera sample: is it above the threshold? returns true when a motion event should be sent now
  feed(above,t){
   if(above){if(start==null)start=t;lastAbove=t}
   else if(t-lastAbove>grace)start=null;
   if(above&&start!=null&&t-start>=sustain&&t-lastSent>=gap){lastSent=t;return true}
   return false},
  sustained(t){return start==null?0:t-start},   // ms of motion so far (sent with each event)
  reset(){start=null;lastAbove=-1e15}}};
})();
