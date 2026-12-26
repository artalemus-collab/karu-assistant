// The app's Music tab: a now-playing bar that controls the dashboard's player through /music/cmd (the phone plays
// no audio) and the shared library/playlist view from library.js. All remote text via textContent.
(()=>{
const Q=s=>document.querySelector(s);
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
function el(tag,props,...kids){const e=document.createElement(tag);
 for(const[k,v]of Object.entries(props||{})){if(v==null||v===false)continue;
  if(k==="text")e.textContent=String(v);else if(k==="class")e.className=v;else if(k==="on")e.onclick=v;else e.setAttribute(k,v)}
 for(const k of kids)if(k!=null&&k!==false)e.appendChild(typeof k==="string"?document.createTextNode(k):k);
 return e}
document.head.insertAdjacentHTML("beforeend",`<style>
#mnow{display:flex;align-items:center;gap:10px;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:10px;margin-bottom:10px;flex-wrap:wrap}
#mnow .cv{width:56px;height:56px;border-radius:10px;object-fit:cover;background:var(--chip);display:grid;place-items:center;flex:none}
#mnow .tt{flex:1;min-width:140px}#mnow .tt b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#mnow .tt small{color:var(--mut)}#mnow .tt small.src{display:block;color:var(--acc);font-weight:600;font-size:12px}#mnow .tt small.src:empty{display:none}
#mnow .bt{background:var(--chip);color:var(--tx);border:0;border-radius:999px;width:46px;height:46px;font-size:18px;cursor:pointer}
#mnow .bt.big{background:var(--acc);color:var(--acc2);width:54px;height:54px}
#mnow .vol{display:flex;align-items:center;gap:6px;width:100%}#mnow .vol input{flex:1;accent-color:var(--acc)}
#mnow .hint{width:100%;font-size:12px;color:var(--mut)}#mnow .hint.warn{color:var(--bad)}
.mlib{height:calc(100dvh - 300px);min-height:360px;border:1px solid var(--line);border-radius:16px;background:var(--card);overflow:hidden}
</style>`);
let timer=0,drag=false;
async function call(b){if(!tok()){Q("#dlg").showModal();return}
 try{const r=await fetch("/music/cmd",{method:"POST",headers:{"Content-Type":"application/json","X-Token":tok(),"X-Profile":(()=>{try{return localStorage.profile||"home"}catch(e){return"home"}})()},body:JSON.stringify(b)});
  if(r.status===401){Q("#dlg").showModal();return}const j=await r.json();if(j.state)paint(j.state)}catch(e){}}
function paint(s){const box=Q("#mnow");if(!box)return;const t=s.track;
 box.querySelector(".tt b").textContent=t?t.title:"Nothing playing";
 box.querySelector(".tt small:not(.src)").textContent=t?[t.artist,t.album].filter(Boolean).join(" · "):"Pick something below";
 const sc=box.querySelector(".tt .src");if(sc)sc.textContent=t?s.source||"":"";
 const cv=box.querySelector(".cv"),u=t&&typeof t.coverUrl==="string"&&/^\/music\/media\/cover\//.test(t.coverUrl)?t.coverUrl:"";
 if(cv.dataset.u!==u){cv.dataset.u=u;cv.textContent="";if(u){const i=el("img",{class:"cv",alt:""});i.src=u;cv.replaceWith(i);i.dataset.u=u}else cv.textContent="♪"}
 box.querySelector(".bt.big").textContent=s.playing?"⏸":"▶";box.querySelector(".bt.lk").textContent=t&&t.liked?"♥":"♡";
 if(!drag)box.querySelector(".vol input").value=s.volume??60;
 const h=box.querySelector(".hint");h.textContent=s.player_online?"Plays on the dashboard":"The dashboard isn't open, so nothing will sound yet";h.classList.toggle("warn",!s.player_online)}
async function poll(){if(!Q("#mnow")){clearInterval(timer);return}if(!tok()||document.hidden)return;   // no ?player=1: the phone is not a player
 try{const r=await fetch("/music/state",{headers:{"X-Token":tok()}});if(r.ok)paint(await r.json())}catch(e){}}
window.musicMount=function(){const c=Q("#composer");Q("#list").textContent="";c.textContent="";
 const vol=el("input",{type:"range",min:"0",max:"100",step:"1","aria-label":"Volume"});
 vol.oninput=()=>{drag=true};vol.onchange=()=>{drag=false;call({cmd:"volume",value:+vol.value})};
 c.append(el("div",{id:"mnow"},el("div",{class:"cv",text:"♪"}),el("div",{class:"tt"},el("small",{class:"src"}),el("b",{text:"…"}),el("small",{text:""})),
  el("button",{class:"bt","aria-label":"Previous",on:()=>call({cmd:"prev"}),text:"⏮"}),el("button",{class:"bt big","aria-label":"Play or pause",on:()=>call({cmd:"toggle"}),text:"▶"}),
  el("button",{class:"bt","aria-label":"Next",on:()=>call({cmd:"next"}),text:"⏭"}),el("button",{class:"bt","aria-label":"Less of this song",on:()=>call({cmd:"down"}),text:"👎"}),el("button",{class:"bt lk","aria-label":"I like this song",on:()=>call({cmd:"love"}),text:"♡"}),el("div",{class:"vol"},"🔉",vol),el("div",{class:"hint"})));
 const box=el("div",{class:"mlib"});c.append(box);
 if(!tok()){Q("#dlg").showModal()}
 window.Library(box,{}).show("artists");
 clearInterval(timer);poll();timer=setInterval(poll,2000)};
})();
