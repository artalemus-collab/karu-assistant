// Live automation status view, shared by the dashboard panel (dashx.js) and the app's Automations tab.
// window.AutoView(root, {onClose}) -> {show(), clear(), shown}. Reads /automations/status every 3 s while shown;
// all times and sentences come from the server (the home time zone); remote text only via textContent.
(()=>{
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
function el(tag,props,...kids){const e=document.createElement(tag);
 for(const[k,v]of Object.entries(props||{})){if(v==null||v===false)continue;
  if(k==="text")e.textContent=String(v);else if(k==="class")e.className=v;else if(k==="on")e.onclick=v;else e.setAttribute(k,v)}
 for(const k of kids)if(k!=null&&k!==false)e.appendChild(typeof k==="string"?document.createTextNode(k):k);
 return e}
document.head.insertAdjacentHTML("beforeend",`<style>
.autoview{display:flex;flex-direction:column;min-height:0;height:100%;position:relative}
.autoview .navbar{display:flex;align-items:center;gap:10px;padding:12px;border-bottom:1px solid var(--line)}
.autoview .navt{flex:1;font-weight:700;font-size:20px}
.autoview .nb{background:var(--chip);color:var(--tx);border:0;border-radius:999px;min-height:48px;padding:0 18px;font:inherit;font-size:16px;cursor:pointer;flex:none}
.autoview .nb.big{background:var(--acc);color:var(--acc2);font-weight:700}
.autoview .navbody{flex:1;min-height:0;overflow-y:auto;padding:14px}
.av-glob{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px}
.av-pill{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:6px 12px;font-size:14px;background:var(--chip)}
.av-pill.ok::before,.av-pill.bad::before{content:"";width:9px;height:9px;border-radius:50%;background:var(--ok)}.av-pill.bad::before{background:var(--bad)}
.av-warn{color:var(--bad);font-size:15px;margin:4px 0}
.av-card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px;margin-bottom:12px;position:relative;overflow:hidden}
.av-card.run{border-color:var(--run)}
.av-card.run::after{content:"";position:absolute;left:0;bottom:0;height:4px;width:40%;background:var(--run);animation:avs 1.2s infinite ease-in-out}
@keyframes avs{0%{margin-left:-40%}100%{margin-left:100%}}
.av-top{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.av-name{font-weight:700;font-size:19px;flex:1;min-width:140px}
.av-chip{border-radius:999px;padding:4px 12px;font-size:13px;font-weight:700;color:#fff}
.av-chip.armed{background:#16a34a}.av-chip.running{background:#2563eb}.av-chip.waiting_cooldown,.av-chip.waiting{background:#d97706}
.av-chip.paused,.av-chip.disabled{background:#6b7280}.av-chip.error{background:#dc2626}
.av-line{margin:6px 0 0;font-size:15px}.av-mut{color:var(--mut);font-size:14px;margin:4px 0 0}
.av-acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.av-confirm{margin-top:10px;padding:10px;border-radius:12px;background:var(--chip);display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.av-log{font-size:14px}.av-log div{padding:6px 0;border-bottom:1px solid var(--line)}.av-log b.ok{color:var(--ok)}.av-log b.bad{color:var(--bad)}
</style>`);
const STATE_TEXT={armed:"Armed",running:"Running",waiting:"Waiting",waiting_cooldown:"Cooling down",paused:"Paused",disabled:"Off",error:"Error"};
function dur(s){s=Math.max(0,Math.round(s));if(s<60)return s+" s";const m=Math.floor(s/60);if(m<60)return m+" min";const h=Math.floor(m/60);return h<48?h+" h "+(m%60)+" min":Math.floor(h/24)+" days"}
function camText(c){   // the dashboard's camera, as it reported it
 const m=c.mode?`Camera ${c.mode}: `:"Camera: ";
 if(c.reason==="blocked")return m+"blocked by the browser";
 if(c.hold)return m+`manual hold (${c.hold.on?"on":"off"}), ${Math.max(1,Math.ceil(c.hold.remaining_s/60))} min left`;
 return m+(c.on?"on":"off")}
const hhmm=iso=>typeof iso==="string"&&iso.length>=16?iso.slice(11,16):"";
const day=iso=>typeof iso==="string"?iso.slice(0,10):"";

window.AutoView=function(root,opts){opts=opts||{};root.classList.add("autoview");
 let shown=false,S=null,fetchedAt=0,logRows=[],timer=0,tickT=0,confirm=null,msg="",body=null,quietUntil=0,stale=false;
 // while a finger or the wheel is on the list, the 3 s refresh waits: a rebuild mid-swipe stops the scroll, mid-tap eats the click
 const hold=()=>{quietUntil=Date.now()+800};
 async function api(path,o){o=o||{};const r=await fetch(path,{...o,headers:{"Content-Type":"application/json","X-Token":tok()}});
  const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||("error "+r.status));return j}
 async function poll(now){if(!shown)return;try{S=await api("/automations/status");fetchedAt=Date.now();logRows=await api("/automations/log?limit=20");msg=""}catch(e){msg=e.message}render(now)}
 async function act(path,body){try{const j=await api(path,{method:"POST",body:JSON.stringify(body||{})});return j}catch(e){msg=e.message;render(true);return null}}
 async function runNow(r,ok){const j=await act(`/automations/${encodeURIComponent(r.id)}/run-now`,ok?{confirm:true}:{});
  if(j&&j.needs_confirm){confirm={id:r.id,text:j.message};render(true);return}confirm=null;poll(true)}
 function cd(r){return r.countdown_s==null?null:r.countdown_s-(Date.now()-fetchedAt)/1000}
 function card(r){const c=el("div",{class:"av-card"+(r.state==="running"?" run":"")});
  c.append(el("div",{class:"av-top"},el("div",{class:"av-name",text:r.name}),el("span",{class:"av-chip "+r.state,text:STATE_TEXT[r.state]||r.state})));
  c.append(el("div",{class:"av-mut",text:r.trigger}),el("div",{class:"av-line",text:r.waiting_for}));
  if(r.description)c.append(el("div",{class:"av-mut",text:r.description}));
  if(r.running)c.append(el("div",{class:"av-line",text:r.running.total?`Step ${r.running.step} of ${r.running.total}`+(r.running.action_label?" — "+r.running.action_label:""):"Now: "+(r.running.label||"running")}));
  const left=cd(r);if(r.next_run_local&&r.enabled)c.append(el("div",{class:"av-line","data-cd":r.id,text:`Next: ${r.next_run_local}`+(left!=null?` · in ${dur(left)}`:"")}));
  if(r.cooldown_remaining)c.append(el("div",{class:"av-mut",text:`Cooldown: ${dur(r.cooldown_remaining)} left`}));
  const lr=r.last_run;c.append(el("div",{class:"av-mut",text:lr?`Last run ${day(lr.time)===day(S.now)?"today":day(lr.time)} at ${hhmm(lr.time)}: ${lr.ok?"✓":"✗"} ${lr.message||""}`:"Hasn't run yet"}));
  c.append(el("div",{class:"av-mut",text:`${r.runs_today} run${r.runs_today===1?"":"s"} today`}));
  r.warnings.forEach(w=>c.append(el("div",{class:"av-warn",text:"⚠ "+w})));
  c.append(el("div",{class:"av-acts"},
   el("button",{class:"nb","aria-label":r.enabled?"Pause":"Resume",on:async()=>{await act(`/automations/${encodeURIComponent(r.id)}/${r.enabled?"pause":"resume"}`);poll(true)},text:r.enabled?"⏸ Pause":"▶ Resume"}),
   el("button",{class:"nb",on:()=>runNow(r,false),text:"Run now"})));
  if(confirm&&confirm.id===r.id)c.append(el("div",{class:"av-confirm"},el("span",{text:confirm.text}),
   el("button",{class:"nb big",on:()=>runNow(r,true),text:"Yes, run it"}),el("button",{class:"nb",on:()=>{confirm=null;render(true)},text:"Cancel"})));
  return c}
 function render(now){if(!shown)return;
  if(!now&&Date.now()<quietUntil){stale=true;return}
  stale=false;
  if(!body){root.textContent="";   // built once: the scrolling list keeps its place across refreshes
   root.append(el("div",{class:"navbar"},el("div",{class:"navt",text:"Automations"}),opts.onClose?el("button",{class:"nb","aria-label":"Close",on:opts.onClose,text:"✕"}):null));
   body=el("div",{class:"navbody"});root.append(body);
   ["scroll","wheel","touchstart","touchmove","touchend","pointerdown"].forEach(t=>body.addEventListener(t,hold,{passive:true}))}
  const b=body,top=b.scrollTop;b.textContent="";
  if(msg)b.append(el("div",{class:"av-warn",text:msg}));
  if(!S){b.append(el("p",{text:"Loading…"}));return}
  b.append(el("div",{class:"av-glob"},
   el("button",{class:"nb"+(S.paused_all?" big":""),on:async()=>{await act(S.paused_all?"/automations/resume-all":"/automations/pause-all");poll(true)},text:S.paused_all?"▶ Resume all":"⏸ Pause all"}),
   el("span",{class:"av-pill",text:`Quiet hours ${S.quiet_hours.from}–${S.quiet_hours.to}`+(S.quiet_hours.active?" (now)":"")}),
   el("span",{class:"av-pill "+(S.dashboard_connected?"ok":"bad"),text:S.dashboard_connected?"Dashboard connected":"Dashboard not connected"}),
   S.dashboard_camera?el("span",{class:"av-pill "+(S.dashboard_camera.reason==="blocked"?"bad":"ok"),text:camText(S.dashboard_camera)}):null,
   el("span",{class:"av-pill "+(S.home_assistant_ok?"ok":"bad"),text:S.home_assistant_ok?"Home Assistant ok":"Home Assistant unreachable"}),
   el("span",{class:"av-pill",text:`${S.runs_this_hour}/${S.runs_limit} runs this hour`}),
   el("span",{class:"av-pill",text:S.people_home_now.length?"Home: "+S.people_home_now.join(", "):"Nobody home"})));
  S.warnings.forEach(w=>b.append(el("div",{class:"av-warn",text:"⚠ "+w})));
  if(!S.rules.length)b.append(el("p",{class:"av-mut",text:"No automations yet. Add a file to ~/karu/taskd/automations/ (see README.md)."}));
  const order={running:0,error:1,waiting:2,armed:3,waiting_cooldown:4,paused:5,disabled:6};
  [...S.rules].sort((x,y)=>(order[x.state]??9)-(order[y.state]??9)||(x.countdown_s??1e12)-(y.countdown_s??1e12)).forEach(r=>b.append(card(r)));
  b.append(el("h3",{text:"Recent runs"}));
  const lg=el("div",{class:"av-log"});
  if(!logRows.length)lg.append(el("div",{class:"av-mut",text:"Nothing has run yet."}));
  logRows.forEach(e=>lg.append(el("div",{},el("b",{class:e.ok?"ok":"bad",text:e.ok?"✓ ":"✗ "}),`${day(e.time)} ${hhmm(e.time)} · ${e.rule} · ${e.trigger}`+(e.test?" (manual)":"")+" — ",
   (e.actions||[]).map(a=>a.result).join("; ")||e.error||"")));
  b.append(lg);b.scrollTop=top}
 function tick(){if(!shown||!S)return;if(stale&&Date.now()>=quietUntil)return render();root.querySelectorAll("[data-cd]").forEach(n=>{const r=S.rules.find(x=>x.id===n.getAttribute("data-cd"));const left=r&&cd(r);
  if(r&&left!=null)n.textContent=`Next: ${r.next_run_local} · in ${dur(left)}`})}
 return {show(){if(shown)return;shown=true;render();poll();timer=setInterval(poll,3000);tickT=setInterval(tick,1000)},
  clear(){shown=false;clearInterval(timer);clearInterval(tickT);confirm=null;body=null;root.textContent=""},get shown(){return shown}}};
})();
