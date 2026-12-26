// The dashboard as a shell (an OS for the house screen): apps open in windows over the home screen, one shown at a
// time, the others kept running behind (music keeps playing, a page keeps its place). The tab bar sits in the top
// strip next to the clock: 🐻 home, one tab per open window, ⊞ all apps. The launcher lists Karu's own apps (the old
// assistant page, one app per window: /app?only=chat), the sites in config.json, the home
// screen's panels (calendar, lists, ...) and any website: it asks the server first whether the site agrees to be shown
// inside another page (/dash/frame-check, shell.py); one that refuses opens in a browser tab instead.
// What's open is kept in this browser (localStorage) and comes back after a reload, loaded only when shown again.
(()=>{
const Q=s=>document.querySelector(s),D=window.DASH||{};
const gv=(k,d)=>{try{const v=localStorage.getItem(k);return v==null?d:JSON.parse(v)}catch(e){return d}};
const sv=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}};
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
function el(tag,props,...kids){const e=document.createElement(tag);
 for(const[k,v]of Object.entries(props||{})){if(v==null||v===false)continue;
  if(k==="text")e.textContent=String(v);else if(k==="class")e.className=v;else if(k==="on")e.onclick=v;else e.setAttribute(k,v)}
 for(const k of kids)if(k!=null&&k!==false)e.append(typeof k==="string"?document.createTextNode(k):k);
 return e}

// more sites for the menu: "apps" in config.json, [{"name", "icon", "url", "words", "outside"}]
const MORE=((window.KARU_HOME||{}).apps||[]).filter(a=>a&&a.name&&/^https?:/.test(a.url||"")).map((a,i)=>({id:"site"+i,name:a.name,icon:a.icon||"🔗",url:a.url,outside:!!a.outside,group:"Server",words:a.words||[a.name.toLowerCase()]}));
const NAME=(window.PERSONA&&window.PERSONA.name)||"Karu";
const run=id=>()=>window.UI&&window.UI.run(id);
const call=f=>()=>{const fn=window[f];if(fn)fn()};
// win: opens in a window (url). outside: always a browser tab (the site refuses to be shown in another page). home: one of the home screen's panels.
// Does this screen play the house music, or only control it? (⚙︎ Settings; a big screen plays it, a phone doesn't)
const speaker=()=>{const v=gv("houseSpeaker",null);return v==="on"?true:v==="off"?false:innerWidth>=1000&&!/Mobi|Android|iPhone|iPad/i.test(navigator.userAgent)};
const musicUrl=()=>"/lite/web/?house=1"+(speaker()?"":"&speaker=0");
// keep: never closed (Karu Music is the house's speaker: it loads at Start and plays even while not shown)
const APPS=[
 {id:"music",name:"Karu Music",icon:"🎵",get url(){return musicUrl()},group:NAME,keep:true,words:["karu music","the music app","music"]},
 {id:"chat",name:"Chat",icon:"💬",url:"/app?only=chat",group:NAME,words:["chat","assistant"]},
 {id:"research",name:"Research",icon:"🔎",url:"/app?only=research",group:NAME,words:["research"]},
 {id:"tube",name:"Karu-tube",icon:"📺",url:"/tube/",group:NAME,words:["karu tube","karu-tube","youtube","videos"]},
 {id:"faces",name:"Faces",icon:"🙂",url:"/app?only=faces",group:NAME,words:["faces"]},
 {id:"activity",name:"Activity",icon:"🕘",url:"/app?only=all",group:NAME,words:["activity","tasks"]},
 ...MORE,
 {id:"calendar",name:"Calendar",icon:"📅",home:call("openCal"),group:"Home screen"},
 {id:"lists",name:"Lists",icon:"🛒",home:call("openLists"),group:"Home screen"},
 {id:"map",name:"Family map",icon:"🗺️",home:run("map.show"),group:"Home screen"},
 {id:"forecast",name:"Forecast",icon:"🌦️",home:run("weather.days"),group:"Home screen"},
 {id:"automations",name:"Automations",icon:"⚙️",home:call("openAutos"),group:"Home screen"},
 {id:"guide",name:"What "+NAME+" can do",icon:"📖",home:()=>window.openGuide&&window.openGuide("f"),group:"Home screen"},
];
for(const k of ["music","tube"])if(!(window.KARU_HOME||{})[k])APPS.splice(APPS.findIndex(a=>a.id===k),1);   // projects of their own: only when they're installed
const byId=id=>APPS.find(a=>a.id===id);
const keeps=w=>!!(w&&w.app&&(byId(w.app)||{}).keep);

document.head.insertAdjacentHTML("beforeend",`<style>
#top{gap:14px}#top>div:last-child{flex:none}
#osbar{flex:1;min-width:0;display:flex;align-items:center;justify-content:flex-end;gap:6px;overflow-x:auto;scrollbar-width:none;padding:2px}
#osbar::-webkit-scrollbar{display:none}
#osbar button{flex:none;display:flex;align-items:center;gap:7px;min-height:46px;max-width:210px;padding:0 15px;border-radius:999px;font:inherit;font-size:15px;cursor:pointer;
 color:var(--tx);background:rgba(20,25,38,.62);border:1px solid rgba(255,255,255,.12);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px)}
#osbar button span.n{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#osbar button.on{background:var(--acc);color:var(--acc2);border-color:transparent;font-weight:700}
#osbar button.tool{padding:0;width:46px;justify-content:center;font-size:17px}
#osbar .sep{flex:none;width:1px;height:28px;background:rgba(255,255,255,.18);margin:0 4px}
#osbar button.home.talk{box-shadow:0 0 0 3px rgba(255,138,61,.55)}
#osbar button .x{margin-left:2px;opacity:.65;font-size:13px}
#wins{position:fixed;left:14px;right:14px;top:var(--shell-top,92px);bottom:14px;z-index:18;pointer-events:none}
.win{position:absolute;inset:0;border-radius:20px;overflow:hidden;background:var(--bg);border:1px solid rgba(255,255,255,.13);box-shadow:0 18px 50px rgba(0,0,0,.5);
 visibility:hidden;opacity:0;transform:scale(.985);transition:opacity .18s,transform .18s,visibility 0s .18s}
.win.on{visibility:visible;opacity:1;transform:none;pointer-events:auto;transition:opacity .18s,transform .18s}
.win iframe{width:100%;height:100%;border:0;display:block;background:var(--bg)}
.win .wmsg{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:24px;color:var(--mut)}
.win .wmsg h3{color:var(--tx);margin:0 0 8px;font-size:22px}.win .wmsg .row{justify-content:center;flex-wrap:wrap}
.win .wmsg button{background:var(--chip);color:var(--tx);border:0;border-radius:999px;padding:12px 20px;font:inherit;cursor:pointer}.win .wmsg button.go{background:var(--acc);color:var(--acc2)}
body.winopen #grid,body.winopen #slots{visibility:hidden}
#launcher{position:fixed;inset:0;z-index:57;display:none;overflow-y:auto;padding:28px max(16px,calc(50vw - 520px)) 40px;
 background:rgba(8,10,18,.78);-webkit-backdrop-filter:blur(22px) saturate(1.1);backdrop-filter:blur(22px) saturate(1.1)}
#launcher.open{display:block}
#launcher .lhead{display:flex;align-items:center;gap:10px;margin-bottom:18px}#launcher .lhead h2{flex:1;margin:0;font-size:26px}
#launcher .lx{background:var(--chip);color:var(--tx);border:0;border-radius:999px;width:48px;height:48px;font-size:18px;cursor:pointer}
#launcher form{display:flex;gap:8px;margin-bottom:6px}
#launcher form input{flex:1;min-width:0;padding:14px 16px;border-radius:14px;border:1px solid var(--line);background:rgba(20,25,38,.8);font-size:17px}
#launcher .lnote{min-height:20px;font-size:14px;color:var(--mut);margin-bottom:8px}
#launcher h4{margin:18px 0 10px;font-size:13px;color:var(--mut);text-transform:uppercase;letter-spacing:.1em}
#launcher .lgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(132px,1fr));gap:10px}
#launcher .tile{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;min-height:112px;padding:12px 8px;border-radius:20px;cursor:pointer;
 background:rgba(24,29,43,.78);border:1px solid rgba(255,255,255,.1);color:var(--tx);font:inherit;font-size:15px;text-align:center}
#launcher .tile:hover,#launcher .tile:focus-visible{border-color:var(--acc);outline:0}
#launcher .tile .i{font-size:38px;line-height:1}#launcher .tile small{color:var(--mut);font-size:12px}
#launcher .tile .un{position:absolute;top:6px;right:6px;background:none;border:0;color:var(--mut);font-size:14px;padding:6px;cursor:pointer}
#launcher .tile.run::after{content:"";position:absolute;bottom:9px;width:6px;height:6px;border-radius:50%;background:var(--acc)}
@media(max-width:1000px){
 #top{flex-wrap:wrap}#osbar{order:3;flex:1 1 100%;justify-content:flex-start}
 #osbar button{min-height:42px;padding:0 12px}#osbar button.tool{width:42px}
 #wins{left:0;right:0;bottom:0}.win{border-radius:16px 16px 0 0}
 body.winopen{overflow:hidden}
 #launcher .lgrid{grid-template-columns:repeat(auto-fill,minmax(96px,1fr))}#launcher .tile{min-height:96px}#launcher .tile .i{font-size:32px}}
</style>`);

const bar=el("nav",{id:"osbar","aria-label":"Open apps"});
const top=Q("#top");top.insertBefore(bar,top.lastElementChild);
const wins=el("div",{id:"wins"});document.body.append(wins);
const lch=el("div",{id:"launcher",role:"dialog","aria-label":"All apps"});document.body.append(lch);

// ---- windows: {key, app?, url, name, icon, frame, box, loaded} ----
let W=[],shown=null;   // shown: the window on screen (null = the home screen)
const keyOf=url=>{try{const u=new URL(url,location.href);return u.origin===location.origin?u.pathname+u.search:u.href}catch(e){return url}};
const save=()=>sv("shellWins",{open:W.map(w=>({app:w.app||null,url:w.url,name:w.name,icon:w.icon})),shown:shown?shown.key:null});
function place(){const r=top.getBoundingClientRect();document.documentElement.style.setProperty("--shell-top",Math.round(r.bottom+(innerWidth>1000?14:8))+"px")}
addEventListener("resize",place);new ResizeObserver(place).observe(top);

function load(w){if(w.loaded)return;w.loaded=true;
 const f=w.frame=el("iframe",{title:w.name,allow:"microphone; camera; autoplay; fullscreen; clipboard-write; geolocation",referrerpolicy:"strict-origin-when-cross-origin"});
 f.addEventListener("load",()=>{let same=false;try{same=!!f.contentWindow.document}catch(e){}
  if(!same)return;
  if(D.adoptFrame)D.adoptFrame(f);   // its speech and mic duck the music (dash.html)
  try{const d=f.contentWindow.document;["pointerdown","keydown","wheel"].forEach(t=>d.addEventListener(t,()=>D.touch&&D.touch(),{passive:true}))}catch(e){}});
 f.src=w.url;w.box.append(f)}

function paint(){bar.textContent="";
 const home=el("button",{class:"home"+(shown?"":" on"),title:"Home screen","aria-label":"Home screen",on:()=>Shell.home()},el("span",{text:"🐻"}),el("span",{class:"n",text:NAME}));
 bar.append(home);
 for(const w of W){const on=w===shown;
  const b=el("button",{class:on?"on":"",title:w.name,on:()=>on?null:Shell.focus(w)},el("span",{text:w.icon}),el("span",{class:"n",text:w.name}));
  if(on&&!keeps(w))b.append(el("span",{class:"x",role:"button","aria-label":"Close "+w.name,text:"✕"}));
  bar.append(b)}
 if(shown){bar.append(el("span",{class:"sep"}),
  el("button",{class:"tool",title:"Reload","aria-label":"Reload "+shown.name,on:()=>Shell.reload()},"↻"),
  el("button",{class:"tool",title:"Open in a browser tab","aria-label":"Open "+shown.name+" in a browser tab",on:()=>outside(shown.url)},"↗"))}
 bar.append(el("button",{class:"tool",title:"All apps","aria-label":"All apps",on:()=>Shell.launcher(true)},"⊞"));
 const t=bar.querySelector("button.on");if(t&&t.scrollIntoView)t.scrollIntoView({block:"nearest",inline:"nearest"})}
bar.addEventListener("click",e=>{if(e.target.classList&&e.target.classList.contains("x")){e.stopPropagation();Shell.close(shown)}},true);

function show(w){shown=w;if(w&&innerWidth<=1000)scrollTo(0,0);for(const x of W){x.box.classList.toggle("on",x===w);x.box.inert=x!==w}
 if(w)load(w);document.body.classList.toggle("winopen",!!w);
 if(w&&window.closeMenu)window.closeMenu();
 place();paint();save();if(D.touch)D.touch()}

function outside(url){try{window.open(new URL(url,location.href).href,"_blank","noopener")}catch(e){}}

function make(o){const w={key:keyOf(o.url),app:o.app||null,url:o.url,name:o.name,icon:o.icon,loaded:false};
 w.box=el("div",{class:"win"});w.box.inert=true;wins.append(w.box);W.push(w);return w}

// a website someone typed: ask the server whether it agrees to be shown here first
async function openSite(url,name){let u;try{u=new URL(/^[a-z]+:\/\//i.test(url)?url:"https://"+url)}catch(e){return {ok:false,why:"That doesn't look like a web address."}}
 if(!/^https?:$/.test(u.protocol))return {ok:false,why:"Only web addresses (http or https)."};
 const k=keyOf(u.href),have=W.find(x=>x.key===k);if(have){Shell.focus(have);return {ok:true}}
 if(u.origin!==location.origin){let chk={ok:true};
  try{const r=await fetch("/dash/frame-check?url="+encodeURIComponent(u.href),{headers:{"X-Token":tok()}});if(r.ok)chk=await r.json()}catch(e){}
  if(!chk.ok){const w=make({url:u.href,name:name||u.hostname.replace(/^www\./,""),icon:"🌐"});w.loaded=true;
   w.box.append(el("div",{class:"wmsg"},el("div",{},el("h3",{text:w.name+" won't open inside the dashboard"}),el("div",{text:chk.why?"("+chk.why+")":""}),
    el("div",{class:"row"},el("button",{class:"go",on:()=>{outside(u.href);Shell.close(w)},text:"Open in a browser tab"}),
     el("button",{on:()=>{w.box.textContent="";w.loaded=false;load(w)},text:"Try here anyway"})))));
   Shell.focus(w);return {ok:true}}}
 Shell.focus(make({url:u.href,name:name||u.hostname.replace(/^www\./,""),icon:"🌐"}));return {ok:true}}

// ---- the launcher ----
const pins=()=>gv("shellPins",[]);
function tile(icon,name,sub,f,extra){const t=el("button",{class:"tile",type:"button",on:f},el("span",{class:"i",text:icon}),el("span",{text:name}),sub?el("small",{text:sub}):null);if(extra)t.append(extra);return t}
function paintLauncher(){lch.textContent="";const note=el("div",{class:"lnote"});
 const inp=el("input",{type:"text",inputmode:"url",autocomplete:"off",placeholder:"Open a website: type its address","aria-label":"Website address"});
 const form=el("form",{},inp,el("button",{class:"go",type:"submit",text:"Open"}),el("button",{class:"lx",type:"button",title:"Keep it in the launcher","aria-label":"Keep it in the launcher",text:"📌",
  on:()=>{const v=inp.value.trim();if(!v){note.textContent="Type an address first.";inp.focus();return}
   let u;try{u=new URL(/^[a-z]+:\/\//i.test(v)?v:"https://"+v)}catch(e){note.textContent="That doesn't look like a web address.";return}
   const p=pins().filter(x=>x.url!==u.href);p.push({url:u.href,name:u.hostname.replace(/^www\./,"")});sv("shellPins",p);paintLauncher()}}));
 form.onsubmit=async e=>{e.preventDefault();const v=inp.value.trim();if(!v){inp.focus();return}note.textContent="Opening…";
  const r=await openSite(v);if(r.ok)Shell.launcher(false);else note.textContent=r.why};
 lch.append(el("div",{class:"lhead"},el("h2",{text:"All apps"}),el("button",{class:"lx","aria-label":"Close",on:()=>Shell.launcher(false),text:"✕"})),form,note);
 const groups=[...new Set(APPS.map(a=>a.group))];
 for(const g of groups){const grid=el("div",{class:"lgrid"});
  for(const a of APPS.filter(x=>x.group===g)){const t=tile(a.icon,a.name,a.outside?"opens in a browser tab":"",()=>{Shell.launcher(false);Shell.open(a.id)});
   if(W.some(w=>w.app===a.id))t.classList.add("run");grid.append(t)}
  lch.append(el("h4",{text:g}),grid)}
 const P=pins();if(P.length){const grid=el("div",{class:"lgrid"});
  for(const p of P){const un=el("span",{class:"un",role:"button","aria-label":"Take "+p.name+" out of the launcher",text:"✕"});
   un.onclick=e=>{e.stopPropagation();sv("shellPins",pins().filter(x=>x.url!==p.url));paintLauncher()};
   const t=tile("🌐",p.name,"",async()=>{const r=await openSite(p.url,p.name);if(r.ok)Shell.launcher(false);else note.textContent=r.why},un);
   if(W.some(w=>w.key===keyOf(p.url)))t.classList.add("run");grid.append(t)}
  lch.append(el("h4",{text:"Websites"}),grid)}}
lch.addEventListener("click",e=>{if(e.target===lch)Shell.launcher(false)});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&lch.classList.contains("open"))Shell.launcher(false)});

const Shell=window.Shell={
 get shown(){return !!shown},get current(){return shown?{name:shown.name,app:shown.app,url:shown.url}:null},
 get windows(){return W.map(w=>({name:w.name,app:w.app,url:w.url}))},
 open(id){const a=byId(id);if(!a)return false;
  if(a.home){if(shown)show(null);a.home();return true}
  if(a.outside){outside(a.url);return true}
  const w=W.find(x=>x.app===id)||make({app:id,url:a.url,name:a.name,icon:a.icon});show(w);return true},
 openUrl:openSite,
 focus(w){if(W.includes(w))show(w)},
 home(){if(shown)show(null)},
 close(w){w=w||shown;if(!w||keeps(w))return;const i=W.indexOf(w);if(i<0)return;W.splice(i,1);w.box.remove();
  if(shown===w){show(null)}else{paint();save()}},
 reload(){if(!shown)return;const w=shown;if(w.frame){try{w.frame.contentWindow.location.reload()}catch(e){w.frame.src=w.url}}else{w.box.textContent="";w.loaded=false;load(w)}},
 // Karu Music, the house's speaker: loaded (not shown) at Start; music() is its hooks (karumusic-house.js) once it runs
 ensureMusic(){const a=byId("music");if(!a)return null;let w=W.find(x=>x.app==="music");if(!w){w=make({app:"music",url:a.url,name:a.name,icon:a.icon});W.splice(W.indexOf(w),1);W.unshift(w)}   // its tab comes first
  load(w);paint();save();return w},
 music(){const w=W.find(x=>x.app==="music");try{return w&&w.frame&&w.frame.contentWindow.KM_HOUSE||null}catch(e){return null}},
 get musicShown(){return !!(shown&&shown.app==="music")},
 get speaker(){return speaker()},
 setSpeaker(on){sv("houseSpeaker",on?"on":"off");const w=W.find(x=>x.app==="music");if(w&&w.frame){w.url=musicUrl();w.frame.src=w.url}save()},
 launcher(o){lch.classList.toggle("open",!!o);if(o){paintLauncher();if(window.closeMenu)window.closeMenu();if(D.touch)D.touch()}},
};

// the home screen's own panels (player, navigator, calendar, ...) open on the home screen: show it when one opens
const PANELS=["navopen","playeropen","libopen","autoopen","ytwopen","mapopen","calopen","listsopen"];
let had=new Set();
new MutationObserver(()=>{const now=new Set(PANELS.filter(c=>document.body.classList.contains(c)));
 for(const c of now)if(!had.has(c)&&shown){show(null);break}had=now}).observe(document.body,{attributes:true,attributeFilter:["class"]});
// an app of ours asks for the home screen (its 🏠 button or a swipe from the right edge: ui.html)
addEventListener("message",e=>{if(e.origin===location.origin&&e.data&&e.data.type==="dash-home"&&W.some(w=>w.frame&&w.frame.contentWindow===e.source))Shell.home()});
// a window being used keeps the screen awake (as the library does); Karu talking shows on the home button
setInterval(()=>{if(shown&&!document.hidden&&D.touch)D.touch();const h=bar.querySelector("button.home");if(h)h.classList.toggle("talk",!!(shown&&D.speaking))},2000);

// voice: "open files", "show the photos", "close this app", "show all apps" (screen.py picks from these)
if(window.UI){
 const openers=APPS.filter(a=>a.url&&!a.home).map(a=>{const w=a.words||[a.name.toLowerCase()];
  return {id:"apps.open_"+a.id,label:"Open "+a.name,done:"Opening "+a.name+".",phrases:w.flatMap(x=>["open "+x,"show "+x,"open the "+x,"show me the "+x,"go to "+x]),
   keywords:w.flatMap(x=>x.split(" ")),available:()=>!(shown&&shown.app===a.id),why:"it's already on the screen",run:()=>Shell.open(a.id)}});
 window.UI.register("apps",[...openers,
  {id:"apps.close",label:"Close the app on the screen",done:"Closed it.",phrases:["close the app","close this app","close this window","close it","close the window"],keywords:["close","app","window"],
   available:()=>!!shown&&!keeps(shown),why:()=>shown?"Karu Music stays open (it plays the music); say go home":"no app is open",run:()=>Shell.close()},
  {id:"apps.launcher",label:"Show all apps",done:"Here are all the apps.",phrases:["show all apps","show the apps","open the launcher","all apps","what apps are there"],keywords:["apps","launcher"],
   available:()=>!lch.classList.contains("open"),why:"they're already showing",run:()=>Shell.launcher(true)},
  {id:"apps.launcher_close",label:"Close the apps list",done:"Closed.",phrases:["close the apps","hide the apps","close the launcher"],keywords:["apps","launcher","close"],
   available:()=>lch.classList.contains("open"),why:"the apps list isn't open",run:()=>Shell.launcher(false)}])}

// ⚙︎ Settings: does this screen play the house music, or only control it
const spk=Q("#spkmode");
if(spk){const mark=()=>spk.querySelectorAll("button").forEach(b=>b.setAttribute("aria-checked",String((b.dataset.v==="on")===speaker())));
 spk.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest("button[data-v]");if(!b)return;Shell.setSpeaker(b.dataset.v==="on");mark()});
 const dlg=Q("#set");if(dlg)new MutationObserver(mark).observe(dlg,{attributes:true,attributeFilter:["open"]});mark()}

// back after a reload: the same tabs (each loads when shown), on the home screen
for(const o of (gv("shellWins",{}).open||[])){if(!o||typeof o.url!=="string")continue;const a=o.app&&byId(o.app);
 if(o.app&&!a)continue;make(a?{app:a.id,url:a.url,name:a.name,icon:a.icon}:{url:o.url,name:String(o.name||"Website").slice(0,60),icon:"🌐"})}
place();paint();save();
})();
