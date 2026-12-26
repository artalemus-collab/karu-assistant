// Navigator panel for the dashboard: recipes, web results, readable pages and YouTube, following /nav/state
// like the music widget. It covers the chat and map columns while open; Karu's column stays.
// Remote text only ever goes in through textContent; remote images and the video get referrerpolicy=no-referrer.
(()=>{
const Q=s=>document.querySelector(s),D=window.DASH||{};
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
const YT_ORIGIN="https://www.youtube-nocookie.com";
const VIDEO_REFERRER="strict-origin-when-cross-origin";   // if YouTube refuses embeds (error 153), "strict-origin-when-cross-origin" sends only this site's origin

document.head.insertAdjacentHTML("beforeend",`<style>
body.navopen #chatpanel,body.navopen #mappanel,body.navopen #wxpanel{display:none}
#navpanel{grid-column:2/4;grid-row:1/3;padding:0;display:flex;flex-direction:column}
#navpanel[hidden]{display:none!important}
.navbar{display:flex;align-items:center;gap:10px;padding:12px;border-bottom:1px solid var(--line)}
.navt{flex:1;min-width:0;font-weight:700;font-size:20px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.nb{background:var(--chip);color:var(--tx);border:0;border-radius:999px;min-height:56px;padding:0 22px;font:inherit;font-size:18px;cursor:pointer;flex:none}
.nb.big{background:var(--acc);color:var(--acc2);font-weight:700}
.navbody{flex:1;min-height:0;overflow-y:auto;padding:16px 18px 24px}
.navbusy .navbody{opacity:.55}
.navmsg{padding:0 18px;color:var(--bad);font-size:15px;min-height:0}
#navpanel h2{margin:0 0 8px;font-size:28px;line-height:1.2}
#navpanel h3{font-size:20px;margin:22px 0 8px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px}
.card,.ocard{display:flex;flex-direction:column;text-align:left;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:0;
 overflow:hidden;color:var(--tx);cursor:pointer;font:inherit}
.cimg{width:100%;height:150px;object-fit:cover;background:var(--chip);display:block}
.cimg.ph{display:grid;place-items:center;font-size:40px}
.ctext{padding:12px 14px 14px}.ctitle{font-weight:700;font-size:18px}.cdom{color:var(--acc);font-size:14px;margin:4px 0}
.csnip{font-size:15px;color:var(--mut);display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.rhead{display:flex;gap:18px;align-items:flex-start;flex-wrap:wrap}
.rimg{width:min(40%,380px);aspect-ratio:4/3;object-fit:cover;border-radius:16px;background:var(--chip)}
.rinfo{flex:1;min-width:240px}.rmeta{font-size:19px;margin:5px 0}.rstar{color:var(--acc);font-weight:700}.rsrc{color:var(--mut);font-size:15px;margin-top:10px}
.ing{columns:2;column-gap:32px;font-size:19px;padding-left:24px;margin:0}.ing li{break-inside:avoid;margin:0 0 8px}
.stepbar{display:flex;align-items:center;gap:10px;margin-top:22px;flex-wrap:wrap}.stepbar h3{flex:1;margin:0!important}
.steps{list-style:none;padding:0;margin:12px 0 0}
.step{display:flex;gap:14px;align-items:flex-start;padding:14px;border-radius:14px;font-size:18px;color:var(--mut);cursor:pointer;line-height:1.45;border:2px solid transparent}
.step .sn{flex:none;width:42px;height:42px;border-radius:50%;background:var(--chip);display:grid;place-items:center;font-weight:700;color:var(--tx);font-size:18px}
.step.cur{background:var(--card);border-color:var(--acc);color:var(--tx);font-size:28px}
.step.cur .sn{background:var(--acc);color:var(--acc2)}
.sec{font-weight:700;margin:16px 0 4px;color:var(--acc);font-size:18px}
.orow{display:flex;gap:12px;overflow-x:auto;padding-bottom:8px}
.ocard{flex:none;width:220px}
.oimg{width:100%;height:124px;object-fit:cover;display:block;background:var(--chip)}
.otitle{padding:8px 10px 2px;font-weight:600;font-size:15px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ometa{padding:0 10px 10px;color:var(--mut);font-size:13px}
.vwrap{position:relative;width:100%;aspect-ratio:16/9;max-height:62vh;background:#000;border-radius:16px;overflow:hidden}
.vid{width:100%;height:100%;border:0;display:block}
.verr{position:absolute;inset:0;display:grid;place-content:center;justify-items:center;gap:16px;text-align:center;background:#000e;font-size:21px;padding:20px}
.verr[hidden]{display:none}
.vtitle{font-size:19px;margin:12px 0 0}
.psrc{display:flex;align-items:center;gap:12px;flex-wrap:wrap;color:var(--mut);margin:8px 0 14px;font-size:16px}.psrc a{color:var(--acc)}
.pimg{max-width:100%;max-height:40vh;border-radius:14px;display:block;margin:6px 0}
.ptext{font-size:19px;line-height:1.6;max-width:62em}.ptext p{margin:0 0 14px}
iframe.orig{width:100%;height:70vh;border:0;border-radius:12px;background:#fff}
@media(max-width:1000px){#navpanel{grid-column:1;grid-row:auto;min-height:80vh}.ing{columns:1}.rimg{width:100%}}
</style>`);

const panel=document.createElement("div");panel.className="panel";panel.id="navpanel";panel.hidden=true;
(Q("#grid")||document.body).appendChild(panel);

// ---- tiny DOM helper: props "text" -> textContent, "on" -> click; nothing here ever sets innerHTML ----
function el(tag,props,...kids){const e=document.createElement(tag);
 for(const[k,v]of Object.entries(props||{})){if(v==null||v===false)continue;
  if(k==="text")e.textContent=String(v);else if(k==="class")e.className=v;else if(k==="on")e.onclick=v;else e.setAttribute(k,v)}
 for(const k of kids)if(k!=null&&k!==false)e.appendChild(typeof k==="string"?document.createTextNode(k):k);
 return e}
const safeUrl=u=>typeof u==="string"&&/^https?:\/\//i.test(u)?u:null;
function img(src,cls){const u=safeUrl(src);if(!u)return null;
 const i=el("img",{class:cls,alt:"",loading:"lazy",referrerpolicy:"no-referrer",decoding:"async"});i.referrerPolicy="no-referrer";
 i.onerror=()=>i.remove();i.src=u;return i}
const stars=(r,v)=>r!=null&&v?`★ ${(+r).toFixed(1)} · ${(+v).toLocaleString()} votes`:"No ratings yet";

let msgT=0;
function msg(t){const m=panel.querySelector(".navmsg");if(!m)return;m.textContent=t||"";clearTimeout(msgT);if(t)msgT=setTimeout(()=>m.textContent="",5000)}

// ---- server ----
let busy=false;
async function cmd(b){if(busy)return;busy=true;panel.classList.add("navbusy");
 try{const r=await fetch("/nav/cmd",{method:"POST",headers:{"Content-Type":"application/json","X-Token":tok()},body:JSON.stringify(b)});
  const j=await r.json().catch(()=>({}));
  if(r.ok&&j.state)apply(j.state);else msg(j.detail||("Something went wrong ("+r.status+")"))}
 catch(e){msg("Can't reach the server")}
 finally{busy=false;panel.classList.remove("navbusy")}}
async function poll(){if(!tok())return;
 try{const r=await fetch("/nav/state",{headers:{"X-Token":tok()}});if(r.ok)apply(await r.json())}catch(e){}}

// ---- state ----
let cur={rev:-1},key="",isOpen=false,ctlSeq=0,vframe=null,vvol=100;
function setOpen(o){if(o===isOpen)return;isOpen=o;panel.hidden=!o;document.body.classList.toggle("navopen",o);
 if(o){closePlayer();closeLibrary();closeAutos();D.wake&&D.wake()}else{vframe=null;panel.textContent="";D.mapResize&&D.mapResize()}}
function keyOf(s){const p=s.payload||{};
 if(s.mode==="video")return "video|"+(p.video&&p.video.id)+"|"+p.index;
 if(s.mode==="recipe"||s.mode==="page")return s.mode+"|"+p.url;
 return s.mode+"|"+(p.query||"")+"|"+(p.results||[]).map(r=>r.url).join(",")}
function apply(s){if(!s||s.rev===cur.rev)return;
 const open=!!s.mode&&s.mode!=="none";setOpen(open);
 if(!open){cur=s;key="";return}
 const k=keyOf(s);cur=s;
 if(k!==key){key=k;render(s)}else if(s.mode==="recipe")highlight(s.step);
 if(s.mode==="video")videoCtl((s.payload||{}).ctl)}
window.navState=()=>cur;   // for debugging in the console

// ---- views ----
function render(s){const p=s.payload||{};panel.textContent="";vframe=null;
 const t={results:p.kind==="recipes"?"Recipes":"Results",recipe:"Recipe",page:"Page",video:"Video"}[s.mode]||"";
 panel.append(el("div",{class:"navbar"},
  el("button",{class:"nb",on:()=>cmd({cmd:"back"}),"aria-label":"Back",text:"← Back"}),
  el("div",{class:"navt",text:s.mode==="results"&&p.query?t+": "+p.query:t}),
  el("button",{class:"nb",on:()=>cmd({cmd:"close"}),"aria-label":"Close",text:"✕ Close"})));
 const body=el("div",{class:"navbody"});panel.append(body,el("div",{class:"navmsg"}));
 ({results:viewResults,recipe:viewRecipe,page:viewPage,video:viewVideo}[s.mode]||(()=>{}))(body,p,s)}

function viewResults(b,p){
 const g=el("div",{class:"cards"});
 (p.results||[]).forEach((r,i)=>g.append(el("button",{class:"card",on:()=>cmd({cmd:"open_result",index:i})},
  img(r.thumbnail,"cimg")||el("div",{class:"cimg ph",text:"🔗"}),
  el("div",{class:"ctext"},el("div",{class:"ctitle",text:r.title||r.url}),el("div",{class:"cdom",text:r.domain||""}),
   el("div",{class:"csnip",text:r.snippet||""})))));
 if(!(p.results||[]).length)g.append(el("p",{text:"Nothing found."}));
 b.append(g)}

function otherCard(o,i,meta,c){return el("button",{class:"ocard",on:()=>cmd(c||{cmd:"open_result",index:i})},
 img(o.image||o.thumbnail,"oimg")||el("div",{class:"oimg"}),el("div",{class:"otitle",text:o.title||""}),el("div",{class:"ometa",text:meta}))}

function viewRecipe(b,p,s){
 const times=[p.prep&&"Prep "+p.prep,p.cook&&"Cook "+p.cook,p.total&&"Total "+p.total].filter(Boolean).join(" · ");
 b.append(el("div",{class:"rhead"},img(p.image,"rimg"),el("div",{class:"rinfo"},
  el("h2",{text:p.name||"Recipe"}),el("div",{class:"rmeta rstar",text:stars(p.rating,p.votes)}),
  times&&el("div",{class:"rmeta",text:times}),p.yield&&el("div",{class:"rmeta",text:"Makes "+p.yield}),
  el("div",{class:"rsrc",text:p.domain||""}))));
 const ing=p.ingredients||[];
 b.append(el("h3",{text:`Ingredients (${ing.length})`}),el("ul",{class:"ing"},...ing.map(t=>el("li",{text:t}))));
 const ol=el("ol",{class:"steps"}),secs=p.sections||[];
 (p.steps||[]).forEach((t,i)=>{const sec=secs.find(x=>x.start===i);if(sec&&sec.name)ol.append(el("li",{class:"sec",text:sec.name}));
  ol.append(el("li",{class:"step","data-i":String(i),on:()=>cmd({cmd:"goto_step",index:i})},el("span",{class:"sn",text:String(i+1)}),el("span",{text:t})))});
 b.append(el("div",{class:"stepbar"},el("h3",{text:`Steps (${(p.steps||[]).length})`}),
  el("button",{class:"nb",on:()=>cmd({cmd:"prev_step"}),text:"◀ Previous"}),el("button",{class:"nb big","data-voice":"next step",on:()=>cmd({cmd:"next_step"}),text:"Next step ▶"})),ol);
 const others=p.others||[];
 if(others.length)b.append(el("h3",{text:"Other recipes"}),
  el("div",{class:"orow"},...others.map((o,i)=>otherCard(o,i,[stars(o.rating,o.votes),o.domain].filter(Boolean).join(" · ")))));
 highlight(s.step,true)}
function highlight(n,instant){panel.querySelectorAll(".step").forEach(li=>li.classList.toggle("cur",+li.dataset.i===n));
 const c=panel.querySelector(".step.cur");if(c&&c.scrollIntoView)c.scrollIntoView({block:"center",behavior:instant?"auto":"smooth"})}

function viewPage(b,p){
 b.append(el("h2",{text:p.title||p.domain||"Page"}));
 const a=safeUrl(p.url),src=el("div",{class:"psrc"},"Source: ",
  a?el("a",{href:a,target:"_blank",rel:"noopener noreferrer",referrerpolicy:"no-referrer",text:p.domain||a}):el("span",{text:p.domain||""}));
 if(p.frameable&&a)src.append(el("button",{class:"nb",on:e=>toggleOriginal(b,a,e.currentTarget),text:"Original site"}));
 b.append(src);const pic=img(p.image,"pimg");if(pic)b.append(pic);   // append(null) would print "null"
 const txt=el("div",{class:"ptext"});
 String(p.text||"").split(/\n+/).filter(x=>x.trim()).forEach(par=>txt.append(el("p",{text:par})));
 if(!txt.childNodes.length)txt.append(el("p",{text:"No readable text on this page."}));
 b.append(txt)}
function toggleOriginal(b,u,btn){const txt=b.querySelector(".ptext");let f=b.querySelector("iframe.orig");
 if(f){f.remove();txt.hidden=false;btn.textContent="Original site";return}
 f=el("iframe",{class:"orig",sandbox:"allow-scripts allow-same-origin allow-forms allow-popups",referrerpolicy:"no-referrer",title:"Original site"});
 f.src=u;txt.hidden=true;b.append(f);btn.textContent="Readable text"}

// ---- video (YouTube iframe API over postMessage, enablejsapi=1) ----
function viewVideo(b,p){const v=p.video||{},u=safeUrl(v.embed),wrap=el("div",{class:"vwrap"});
 if(u&&/^https:\/\/www\.youtube-nocookie\.com\/embed\/[\w-]{11}\?/.test(u)){
  vframe=el("iframe",{class:"vid",allow:"autoplay; encrypted-media; fullscreen",allowfullscreen:"",referrerpolicy:VIDEO_REFERRER,title:v.title||"Video"});
  vframe.addEventListener("load",()=>{ytPost({event:"listening",id:1,channel:"widget"})});
  vframe.src=u+"&origin="+encodeURIComponent(location.origin);
  wrap.append(vframe)}
 wrap.append(el("div",{class:"verr",hidden:""}));
 b.append(wrap,el("div",{class:"vtitle",text:[v.title,v.channel,v.duration].filter(Boolean).join(" · ")}));
 const more=(p.results||[]).map((r,i)=>i===p.index?null:otherCard(r,i,[r.channel,r.duration].filter(Boolean).join(" · "),{cmd:"play_video",index:i})).filter(Boolean);
 if(more.length)b.append(el("h3",{text:"More videos"}),el("div",{class:"orow"},...more));
 ctlSeq=(p.ctl&&p.ctl.seq)||0;vvol=100}   // don't replay a control from before this page load
function ytPost(o){try{vframe&&vframe.contentWindow&&vframe.contentWindow.postMessage(JSON.stringify(o),YT_ORIGIN)}catch(e){}}
const ytCmd=(func,args)=>ytPost({event:"command",func,args:args||[],id:1,channel:"widget"});
function videoCtl(c){if(!c||!(c.seq>ctlSeq))return;ctlSeq=c.seq;
 const f={pause:"pauseVideo",play:"playVideo",mute:"mute",unmute:"unMute"}[c.cmd];
 if(f)return ytCmd(f);
 if(c.cmd==="volume_down"||c.cmd==="volume_up"){vvol=Math.max(0,Math.min(100,vvol+(c.cmd==="volume_up"?20:-20)));ytCmd("setVolume",[vvol]);if(vvol>0)ytCmd("unMute")}}
addEventListener("message",e=>{if(!vframe||e.source!==vframe.contentWindow||!/^https:\/\/www\.youtube(-nocookie)?\.com$/.test(e.origin))return;
 let d;try{d=typeof e.data==="string"?JSON.parse(e.data):e.data}catch(x){return}
 if(!d||typeof d!=="object")return;
 if(d.event==="infoDelivery"&&d.info&&typeof d.info.volume==="number")vvol=d.info.volume;
 if(d.event==="onError")videoError(+d.info)});
function videoError(code){const box=panel.querySelector(".verr");if(!box)return;const p=cur.payload||{};
 const why=code===101||code===150?"This video can't be played outside YouTube.":code===100?"This video is no longer available.":
  code===153?"YouTube refused to play the embedded video (error 153).":"This video can't be played here.";
 const next=p.results&&p.index+1<p.results.length;
 box.textContent="";box.append(el("div",{text:why}));
 if(next)box.append(el("button",{class:"nb big","data-voice":"play the next result",on:()=>cmd({cmd:"next_video"}),text:"Play the next result ▶"}));
 box.hidden=false;
 if(window.piperSpeak)window.piperSpeak(why+(next?" Say next video, or tap the button.":""))}

// ================= expanded "now playing" view =================
// Same area as the navigator (opening one closes the other). Plays nothing itself: it drives dash.html's
// audio element and music commands through window.DASH. Lyrics are only displayed here.
document.head.insertAdjacentHTML("beforeend",`<style>
body.playeropen #chatpanel,body.playeropen #mappanel,body.playeropen #wxpanel{display:none}
#playerpanel{grid-column:2/4;grid-row:1/3;padding:0;position:relative;overflow:hidden;display:block}
#playerpanel[hidden]{display:none!important}
.plbg{position:absolute;inset:-40px;z-index:0}.plbg img{width:100%;height:100%;object-fit:cover;filter:blur(40px) brightness(.35);transform:scale(1.1)}
.plx{position:absolute;top:12px;right:12px;z-index:3}
.plmain{position:relative;z-index:1;height:100%;display:grid;grid-template-columns:1fr;place-items:center;padding:24px;overflow:hidden}
.plmain.lyr{grid-template-columns:minmax(260px,40%) 1fr;gap:28px;place-items:stretch}
.plleft{display:flex;flex-direction:column;align-items:center;gap:10px;width:min(100%,560px);max-height:100%;overflow-y:auto;min-height:0}
.plcover{width:min(42vh,100%);aspect-ratio:1;object-fit:cover;border-radius:18px;background:var(--chip);box-shadow:0 20px 50px #000a;display:grid;place-items:center;font-size:80px}
.plmain.lyr .plcover{width:min(32vh,100%)}
.plsrc{font-size:15px;font-weight:600;color:var(--acc);text-align:center;margin-bottom:-6px}.plsrc:empty{display:none}
.pltitle{font-size:30px;font-weight:800;text-align:center;line-height:1.2}.plartist{font-size:21px;text-align:center}.plalbum{font-size:16px;color:var(--mut);text-align:center}
.plprog{display:flex;align-items:center;gap:10px;width:100%;font-size:15px;color:var(--mut)}
.plbar{flex:1;height:10px;background:#ffffff26;border-radius:5px;cursor:pointer;overflow:hidden}.plbar b{display:block;height:100%;width:0;background:var(--acc)}
.plctl{display:flex;gap:12px;align-items:center}
.plb{background:#ffffff1f;color:var(--tx);border:0;border-radius:999px;width:64px;height:64px;font-size:24px;cursor:pointer}
.plb.big{width:80px;height:80px;background:var(--acc);color:var(--acc2);font-size:30px}
.plvol{display:flex;align-items:center;gap:8px;width:min(100%,320px)}.plvol input{flex:1;accent-color:var(--acc)}
.plnext{width:100%}.plnext h4{margin:8px 0 6px;font-size:15px;color:var(--mut);font-weight:600}
.plnext li{display:flex;gap:10px;align-items:center;padding:5px 0;font-size:16px}.plnext img{width:40px;height:40px;border-radius:6px;object-fit:cover;flex:none}
.plnext ol{list-style:none;padding:0;margin:0}.plnext small{display:block;color:var(--mut);font-size:13px}
.pllyrbtn.on{background:var(--acc);color:var(--acc2)}
.pllyrics{overflow-y:auto;min-height:0;padding:30vh 8px;font-size:30px;line-height:1.45;font-weight:600;color:#ffffff66;
 mask-image:linear-gradient(transparent,#000 18%,#000 82%,transparent)}
.pllyrics[hidden]{display:none}
.pllyrics p{margin:0 0 14px;transition:color .3s}.pllyrics.plain p{color:var(--tx)}
.pllyrics p.cur{color:#fff;transform-origin:left}
.lynone{color:var(--mut);font-size:24px;text-align:center;margin-top:20vh}
@media(max-width:1000px){#playerpanel{grid-column:1;grid-row:auto;min-height:85vh}.plmain.lyr{grid-template-columns:1fr}.pllyrics{max-height:50vh;padding:20px 8px}}
</style>`);
const pl=document.createElement("div");pl.className="panel";pl.id="playerpanel";pl.hidden=true;(Q("#grid")||document.body).appendChild(pl);
const gv=k=>{try{return localStorage[k]||""}catch(e){return""}},sv=(k,v)=>{try{localStorage[k]=v}catch(e){}};
let plOpen=false,lyrOn=gv("lyrics")==="1",P={},plKey="",lyr={id:null,data:null},lastManual=0,curLine=-1,volDrag=false;
const fmt=x=>isFinite(x)&&x>0?Math.floor(x/60)+":"+String(Math.floor(x%60)).padStart(2,"0"):"0:00";
const coverOk=u=>typeof u==="string"&&/^\/music\/media\/cover\//.test(u)?u:null;   // our own signed cover URLs only

function buildPlayer(){pl.textContent="";
 P.bgimg=el("img",{alt:""});P.cover=el("div",{class:"plcover",text:"♪"});
 P.src=el("div",{class:"plsrc"});P.title=el("div",{class:"pltitle"});P.artist=el("div",{class:"plartist"});P.album=el("div",{class:"plalbum"});
 P.cur=el("span",{text:"0:00"});P.dur=el("span",{text:"0:00"});P.fill=el("b");
 P.bar=el("div",{class:"plbar",role:"slider","aria-label":"Seek"},P.fill);
 P.bar.onclick=e=>{const a=D.audio,d=a&&a.duration;if(!isFinite(d))return;const r=P.bar.getBoundingClientRect();a.currentTime=d*Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))};
 P.play=el("button",{class:"plb big","aria-label":"Play or pause",on:()=>D.mcmd({cmd:"toggle"}),text:"▶"});
 P.vol=el("input",{type:"range",min:"0",max:"100",step:"1","aria-label":"Volume"});
 P.vol.oninput=e=>{volDrag=true;D.volume(+e.target.value,false)};P.vol.onchange=e=>{volDrag=false;D.volume(+e.target.value,true)};
 P.next=el("ol");P.lyrbtn=el("button",{class:"nb pllyrbtn",on:()=>setLyrics(!lyrOn),text:"📜 Lyrics"});
 P.lyrics=el("div",{class:"pllyrics",hidden:""});
 for(const ev of ["wheel","touchstart","pointerdown","keydown"])P.lyrics.addEventListener(ev,()=>{lastManual=Date.now()},{passive:true});
 P.main=el("div",{class:"plmain"},
  el("div",{class:"plleft"},P.cover,P.src,P.title,P.artist,P.album,el("div",{class:"plprog"},P.cur,P.bar,P.dur),
   el("div",{class:"plctl"},el("button",{class:"plb","aria-label":"Previous",on:()=>D.mprev(),text:"⏮"}),P.play,
    el("button",{class:"plb","aria-label":"Next",on:()=>D.mcmd({cmd:"next"}),text:"⏭"}),
    el("button",{class:"plb","aria-label":"Shuffle",on:()=>D.mcmd({cmd:"shuffle"}),text:"🔀"})),
   el("div",{class:"plvol"},"🔉",P.vol),el("div",{class:"plnext"},el("h4",{text:"Up next"}),P.next),P.lyrbtn),
  P.lyrics);
 pl.append(el("div",{class:"plbg"},P.bgimg),el("button",{class:"nb plx","aria-label":"Close the player",on:closePlayer,text:"✕"}),P.main);
 setLyrics(lyrOn,true)}

function updatePlayer(force){if(!plOpen||!D.music)return;const M=D.music()||{},t=M.track,key=(M.seq||0)+":"+(t?t.id:"");
 P.src.textContent=t?M.source||"":"";   // can change without a new track (radio started from this song)
 if(force||key!==plKey){plKey=key;
  P.title.textContent=t?t.title:"Nothing playing";P.artist.textContent=t?t.artist||"":"Say “play” and an artist, album or genre";
  P.album.textContent=t?t.album||"":"";
  const c=coverOk(t&&t.coverUrl);P.cover.textContent="";
  if(c){const i=el("img",{class:"plcover",alt:""});i.src=c;i.onerror=()=>{i.replaceWith(el("div",{class:"plcover",text:"♪"}))};P.cover.replaceWith(i);P.cover=i}
  else if(P.cover.tagName==="IMG"){const d=el("div",{class:"plcover",text:"♪"});P.cover.replaceWith(d);P.cover=d}else P.cover.textContent="♪";
  if(c)P.bgimg.src=c;else P.bgimg.removeAttribute("src");
  P.next.textContent="";
  (M.upnext||[]).forEach(u=>{const ci=coverOk(u.coverUrl);
   P.next.append(el("li",{},ci?(()=>{const i=el("img",{alt:""});i.src=ci;return i})():null,el("div",{},el("span",{text:u.title||""}),el("small",{text:u.artist||""}))))});
  if(!(M.upnext||[]).length)P.next.append(el("li",{},el("small",{text:"Nothing queued"})));
  curLine=-1;if(lyrOn)loadLyrics(t&&t.id)}
 P.play.textContent=M.playing?"⏸":"▶";if(!volDrag)P.vol.value=M.volume==null?60:M.volume;
 tickPlayer()}

function tickPlayer(){if(!plOpen||!D.audio)return;const a=D.audio,d=a.duration,c=a.currentTime;
 P.cur.textContent=fmt(c);const M=D.music&&D.music()||{};P.dur.textContent=fmt(isFinite(d)&&d>0?d:(M.track&&M.track.duration));
 P.fill.style.width=(isFinite(d)&&d>0?Math.min(100,c/d*100):0)+"%";
 if(lyrOn&&lyr.data&&lyr.data.synced)syncLyrics(c)}

function setLyrics(on,quiet){lyrOn=on;if(!quiet)sv("lyrics",on?"1":"0");if(!P.main)return;
 P.main.classList.toggle("lyr",on);P.lyrics.hidden=!on;P.lyrbtn.classList.toggle("on",on);
 if(on){const M=D.music&&D.music()||{};loadLyrics(M.track&&M.track.id)}}

async function loadLyrics(id){if(!P.lyrics)return;
 if(!id){showLyrics({lines:[]});return}
 if(lyr.id===id&&lyr.data){showLyrics(lyr.data);return}
 lyr={id,data:null};P.lyrics.textContent="";P.lyrics.append(el("div",{class:"lynone",text:"Loading lyrics…"}));
 let d=null;
 try{const r=await fetch("/music/lyrics?id="+encodeURIComponent(id),{headers:{"X-Token":tok()}});if(r.ok)d=await r.json()}catch(e){}
 if(lyr.id!==id)return;
 lyr.data=d&&Array.isArray(d.lines)?d:{lines:[]};showLyrics(lyr.data)}

function showLyrics(d){const box=P.lyrics;box.textContent="";curLine=-1;box.scrollTop=0;
 const lines=(d.lines||[]).filter(l=>l&&typeof l.text==="string");
 box.classList.toggle("plain",!d.synced);
 if(!lines.some(l=>l.text.trim())){box.append(el("div",{class:"lynone",text:"No lyrics found"}));return}
 lines.forEach(l=>box.append(el("p",{"data-t":d.synced&&typeof l.t==="number"?String(l.t):"",text:l.text.trim()||" "})));
 if(d.synced)syncLyrics(D.audio?D.audio.currentTime:0)}

function syncLyrics(time){const ps=P.lyrics.querySelectorAll("p");let k=-1;
 for(let i=0;i<ps.length;i++){const t=parseFloat(ps[i].dataset.t);if(!isNaN(t)&&t<=time+0.25)k=i}
 if(k===curLine)return;
 if(curLine>=0&&ps[curLine])ps[curLine].classList.remove("cur");curLine=k;
 if(k>=0){ps[k].classList.add("cur");if(Date.now()-lastManual>5000&&ps[k].scrollIntoView)ps[k].scrollIntoView({block:"center",behavior:"smooth"})}}

// The player and the library are Karu Music's now, in its window (shell.js, karumusic-house.js): kmView() shows that
// window and runs f on its hooks once it's running (it may still be loading). The old overlay below is no longer opened.
const KMk=()=>(window.Shell&&window.Shell.music())||null;
const kmShown=()=>!!(window.Shell&&window.Shell.musicShown);
function kmView(f){if(!window.Shell)return;if(isOpen)cmd({cmd:"close"});window.Shell.open("music");D.wake&&D.wake();
 let n=0;const go=()=>{const k=KMk();if(k){try{f(k)}catch(e){}}else if(n++<40)setTimeout(go,150)};go()}
function openPlayer(){kmView(k=>k.openPlayer())}
function closePlayer(){if(!plOpen)return;plOpen=false;pl.hidden=true;pl.textContent="";P={};plKey="";
 document.body.classList.remove("playeropen");D.mapResize&&D.mapResize()}
window.openPlayer=openPlayer;window.closePlayer=closePlayer;
if(D.audio)D.audio.addEventListener("timeupdate",tickPlayer);
setInterval(()=>{if(plOpen)updatePlayer(false)},500);

// close: tap outside (but not on the music widget that opens it), or swipe down (not inside the lyrics, which scroll)
document.addEventListener("pointerdown",e=>{if(!plOpen)return;const t=e.target;
 if(pl.contains(t)||(Q("#music")&&Q("#music").contains(t))||t.closest&&t.closest("dialog,#appwrap,#start"))return;closePlayer()},true);
let plSw=null;
pl.addEventListener("touchstart",e=>{const t=e.touches[0];plSw=e.touches.length===1&&!(P.lyrics&&P.lyrics.contains(e.target))&&!(e.target.closest&&e.target.closest("input"))?{x:t.clientX,y:t.clientY}:null},{passive:true});
pl.addEventListener("touchend",e=>{if(!plSw)return;const t=e.changedTouches[0],dy=t.clientY-plSw.y,dx=Math.abs(t.clientX-plSw.x);plSw=null;
 if(dy>100&&dx<dy*.6)closePlayer()},{passive:true});

// ================= music library (shared view in library.js) =================
// Same area as the navigator and the player; opening one closes the others.
document.head.insertAdjacentHTML("beforeend",`<style>
body.libopen #chatpanel,body.libopen #mappanel,body.libopen #wxpanel{display:none}
#libpanel{grid-column:2/4;grid-row:1/3;padding:0;display:flex;flex-direction:column;position:relative}
#libpanel[hidden]{display:none!important}
@media(max-width:1000px){#libpanel{grid-column:1;grid-row:auto;min-height:85vh}}
</style>`);
const lib=document.createElement("div");lib.className="panel";lib.id="libpanel";lib.hidden=true;(Q("#grid")||document.body).appendChild(lib);
let libOpen=false;
const LV=null;   // (library.js's view: Karu Music's Library tab now, openLibrary())
const libTabNow=()=>LV?LV.tab:null;
function openLibrary(tab){kmView(k=>k.tab(tab==="playlists"?2:1))}   // Karu Music's Library (or Playlists) tab
function closeLibrary(){if(!libOpen)return;libOpen=false;lib.hidden=true;if(LV)LV.clear();document.body.classList.remove("libopen");D.mapResize&&D.mapResize()}
window.openLibrary=openLibrary;window.closeLibrary=closeLibrary;
setInterval(()=>{if(libOpen&&D.touch)D.touch()},5000);   // no sleeping while the library is open
const libraryActions=()=>[   // registered by the screen-control section below (UI doesn't exist yet here)
 {id:"library.show",label:"Show the music library",done:"Here's your music library.",phrases:["show the library","open the library","show my music library","open the music library","show my music"],
  keywords:["library","collection"],available:()=>true,run:()=>openLibrary()},
 {id:"library.playlists",label:"Show the playlists",done:"Here are your playlists.",phrases:["show the playlists","show my playlists","open my playlists"],keywords:["playlists","playlist"],
  available:()=>true,run:()=>openLibrary("playlists")},
 {id:"library.artists",label:"Show the artists",done:"Here are the artists.",phrases:["show the artists","show my artists","browse artists"],keywords:["artists"],available:()=>true,run:()=>openLibrary("artists")},
 {id:"library.albums",label:"Show the albums",done:"Here are the albums.",phrases:["show the albums","show my albums","browse albums"],keywords:["albums"],available:()=>true,run:()=>openLibrary("albums")},
 {id:"library.close",label:"Close the library",done:"Closed the library.",phrases:["close the library","hide the library"],keywords:["library","close"],available:kmShown,why:"the library isn't open",run:()=>window.Shell.home()},
];

// ================= automations: status strip, live panel, start toasts (view shared in autoview.js) =================
document.head.insertAdjacentHTML("beforeend",`<style>
body.autoopen #chatpanel,body.autoopen #mappanel,body.autoopen #wxpanel{display:none}
#autopanel{grid-column:2/4;grid-row:1/3;padding:0}#autopanel[hidden]{display:none!important}
#autostrip{border-style:solid;cursor:pointer;justify-content:flex-start;gap:10px;padding:0 16px;font-size:15px;color:var(--tx);display:flex;align-items:center;text-align:left}
#autostrip .dot{width:10px;height:10px;border-radius:50%;background:var(--bad);flex:none}
#autotoast{position:fixed;left:50%;top:18px;transform:translateX(-50%);background:var(--acc);color:var(--acc2);padding:10px 18px;border-radius:999px;font-weight:700;z-index:70;opacity:0;transition:opacity .3s;pointer-events:none}
#autotoast.on{opacity:1}
@media(max-width:1000px){#autopanel{grid-column:1;grid-row:auto;min-height:85vh}}
</style>`);
const ap=document.createElement("div");ap.className="panel";ap.id="autopanel";ap.hidden=true;(Q("#grid")||document.body).appendChild(ap);
let autoOpen=false,autoLastSeq=null,autoS=null,autoAt=0,autoToastT=0;
const AV=window.AutoView?window.AutoView(ap,{onClose:()=>closeAutos()}):null;
function openAutos(){if(!AV)return;if(isOpen)cmd({cmd:"close"});closePlayer();closeLibrary();
 if(!autoOpen){autoOpen=true;ap.hidden=false;document.body.classList.add("autoopen");D.wake&&D.wake();AV.show()}}
function closeAutos(){if(!autoOpen)return;autoOpen=false;ap.hidden=true;if(AV)AV.clear();document.body.classList.remove("autoopen");D.mapResize&&D.mapResize()}
window.openAutos=openAutos;window.closeAutos=closeAutos;
setInterval(()=>{if(autoOpen&&D.touch)D.touch()},5000);
// the free slot next to the music widget becomes the one-line status strip
const strip=Q("#slots .slot");
if(strip){strip.id="autostrip";strip.textContent="Automations…";strip.setAttribute("role","button");strip.onclick=()=>openAutos()}
const sdur=s=>{s=Math.max(0,Math.round(s));const m=Math.floor(s/60);return s<60?s+" s":m<60?m+" min":Math.floor(m/60)+" h "+(m%60)+" min"};
let stripSig="";
function paintStrip(){if(!strip||!autoS)return;const rs=autoS.rules,act=rs.filter(r=>["armed","running","waiting","waiting_cooldown","error"].includes(r.state));
 const nx=act.filter(r=>r.countdown_s!=null).sort((a,b)=>a.countdown_s-b.countdown_s)[0];
 const left=nx?nx.countdown_s-(Date.now()-autoAt)/1000:0;
 const txt=autoS.engine_running===false?"Automations engine not running":!rs.length?"No automations yet":autoS.paused_all?`Automations paused (${rs.length})`:
  `${act.length} active`+(nx?` · next: ${nx.name} ${nx.next_run_local} (in ${sdur(left)})`:"");
 const sig=(autoS.errors_24h?"!":"")+txt;if(sig===stripSig)return;stripSig=sig;   // rebuilt only when the text changes (repaints are costly)
 strip.textContent="";
 if(autoS.errors_24h)strip.appendChild(el("span",{class:"dot",title:"An automation failed in the last 24 hours"}));
 strip.appendChild(el("span",{text:txt}))}
function autoToast(t){let e=Q("#autotoast");if(!e){e=el("div",{id:"autotoast"});document.body.appendChild(e)}
 e.textContent=t;e.classList.add("on");clearTimeout(autoToastT);autoToastT=setTimeout(()=>e.classList.remove("on"),5000)}
async function autoPoll(){const st=Q("#start");if(!tok()||(st&&!st.classList.contains("gone"))||document.hidden)return;
 try{const r=await fetch("/automations/status",{headers:{"X-Token":tok()}});if(!r.ok)return;autoS=await r.json();autoAt=Date.now();
  const top=Math.max(0,...autoS.starts.map(x=>x.seq));
  if(autoLastSeq!==null)autoS.starts.filter(x=>x.seq>autoLastSeq).forEach(x=>autoToast("Automation: "+x.name));
  autoLastSeq=top;paintStrip()}catch(e){}}
setInterval(autoPoll,3000);setInterval(paintStrip,1000);
const automationActions=()=>[
 {id:"automations.show",label:"Show the automations",done:"Here are your automations.",phrases:["show automations","show the automations","show my automations","open automations","open the automations"],
  keywords:["automations","automation","routines"],available:()=>!autoOpen,why:"they're already open",run:openAutos},
 {id:"automations.hide",label:"Close the automations",done:"Closed the automations.",phrases:["hide automations","hide the automations","close automations","close the automations"],
  keywords:["automations","automation"],available:()=>autoOpen,why:"the automations aren't open",run:closeAutos}];

// ================= calendar: month view + upcoming list (agenda.py; voice "show the calendar", a tap on Today) =================
document.head.insertAdjacentHTML("beforeend",`<style>
body.calopen #chatpanel,body.calopen #mappanel,body.calopen #wxpanel{display:none}
#calpanel{grid-column:2/4;grid-row:1/3;padding:18px 20px;display:grid;grid-template-columns:minmax(0,1fr) 300px;grid-template-rows:auto minmax(0,1fr);gap:14px 18px;min-height:0}#calpanel[hidden]{display:none!important}
.calhd{grid-column:1/3;display:flex;align-items:center;gap:10px}.calhd h2{margin:0;font-size:26px;flex:1}
.calhd button{background:var(--chip);color:var(--tx);border:0;border-radius:999px;min-width:42px;height:42px;padding:0 14px;font:inherit;font-size:16px;cursor:pointer}
.calgrid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));grid-auto-rows:minmax(0,1fr);gap:6px;min-height:0}
.calwd{color:var(--mut);font-size:13px;text-align:center;align-self:end;padding-bottom:2px}
.calday{background:rgba(255,255,255,.035);border:1px solid var(--line);border-radius:12px;padding:6px 7px;overflow:hidden;min-height:0;display:flex;flex-direction:column;gap:2px}
.calday.out{opacity:.38}.calday.today{border-color:var(--acc);background:rgba(255,138,61,.09)}
.calday b{font-size:14px}.calday.today b{color:var(--acc)}
.calev{font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;border-left:3px solid var(--run);padding-left:5px}
.calev small{color:var(--mut);margin-left:4px}.calev.reminder{border-color:var(--ok)}.calmore{font-size:12px;color:var(--mut)}
.calside{display:flex;flex-direction:column;min-height:0;gap:10px}.calside h3{margin:0;font-size:15px;color:var(--mut);text-transform:uppercase;letter-spacing:.08em}
.calup{overflow:auto;flex:1;min-height:0}.calup .d{color:var(--mut);font-size:13px;margin:10px 0 3px}
.calup .e{display:flex;align-items:center;gap:8px;padding:4px 0;font-size:16px}.calup .e span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.calup .e small{color:var(--mut);font-variant-numeric:tabular-nums;min-width:44px}
.calup .e button{background:none;border:0;color:var(--mut);font-size:15px;cursor:pointer;padding:2px 6px;border-radius:8px}.calup .e button.sure{background:var(--bad);color:#fff}
.caladd{display:flex;flex-direction:column;gap:6px;border-top:1px solid var(--line);padding-top:10px}.caladd h3{margin:0}
.caladd input,.caladd select{min-width:0;background:var(--chip);border:1px solid var(--line);color:var(--tx);border-radius:12px;padding:10px 12px;font:inherit;font-size:16px;min-height:44px;color-scheme:dark}
.caladd .r{display:flex;gap:6px}.caladd .r>*{flex:1}.caladd .r .x{flex:none}
.caladd button{background:var(--acc);color:var(--acc2);border:0;border-radius:12px;padding:0 14px;min-height:46px;font:inherit;font-weight:700;cursor:pointer}
.caladd button.x{background:var(--chip);color:var(--tx);font-weight:400}
.calday{cursor:pointer}.calday.sel{outline:2px solid var(--acc);outline-offset:-2px}.calup .e span{cursor:pointer}.calup .e.editing span{color:var(--acc)}
.calbatch{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:14px;color:var(--mut)}.calbatch span{flex:1;min-width:120px}
.calbatch button{background:var(--chip);color:var(--tx);border:0;border-radius:10px;min-height:38px;padding:0 10px;font:inherit;font-size:14px;cursor:pointer}.calbatch button.sure{background:var(--bad);color:#fff}
.calmsg{font-size:13px;color:var(--mut);min-height:16px}
@media(max-width:1000px){#calpanel{grid-column:1;grid-row:auto;min-height:85vh;grid-template-columns:1fr}.calhd{grid-column:1}}
</style>`);
const calp=document.createElement("div");calp.className="panel";calp.id="calpanel";calp.hidden=true;(Q("#grid")||document.body).appendChild(calp);
let calOpen=false,calMonth=null,calData=null,calSure=null,calEdit=null,calBatchList=[],calMsg="",calMsgT=0,calForm={title:"",day:"",time:"",repeat:""};   // calEdit: the event being changed
const isoD=d=>d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");
const fromIso=s=>{const[y,m,d]=s.split("-").map(Number);return new Date(y,m-1,d)};
const calHdr=(h,t)=>{const d=fromIso(h),td=fromIso(t),n=Math.round((d-td)/864e5);
 return n===0?"Today":n===1?"Tomorrow":d.toLocaleDateString("en-GB",n>0&&n<7?{weekday:"long"}:{weekday:"long",day:"numeric",month:"long"})};
async function calLoad(){try{fetch("/reminders",{headers:{"X-Token":tok()}}).then(r=>r.ok?r.json():null).then(j=>{if(j){calBatchList=j.reminders;calPaint()}}).catch(()=>{});
 const first=new Date(calMonth.getFullYear(),calMonth.getMonth(),1),start=new Date(first);start.setDate(1-((first.getDay()+6)%7));   // the Monday on or before the 1st
 const [g,u]=await Promise.all([fetch(`/agenda?start=${isoD(start)}&days=42`,{headers:{"X-Token":tok()}}),fetch("/agenda?days=21",{headers:{"X-Token":tok()}})]);
 if(!g.ok||!u.ok)return;calData={start,grid:await g.json(),up:await u.json()};calPaint()}catch(e){}}
function calPaint(){if(!calOpen||!calData)return;const {start,grid,up}=calData,today=grid.today,by={};
 for(const e of grid.events)(by[e.day]=by[e.day]||[]).push(e);
 // the form: what, day (a tap on a day sets it), time (empty: all day), repeat; Add, or Save when an event was tapped
 const F=calForm;if(!F.day)F.day=today;
 const msg=el("div",{class:"calmsg",text:calMsg});
 const inp=el("input",{placeholder:"What? (dentist)",autocomplete:"off","aria-label":"What it is"}),dIn=el("input",{type:"date","aria-label":"Day"}),
  tIn=el("input",{type:"time","aria-label":"Time (empty: all day)"}),rIn=el("select",{"aria-label":"Repeat"},...[["","Once"],["weekly","Every week"],["monthly","Every month"],["yearly","Every year"]].map(([v,t])=>el("option",{value:v,text:t})));
 inp.value=F.title;dIn.value=F.day;tIn.value=F.time;rIn.value=F.repeat;
 inp.oninput=()=>F.title=inp.value;dIn.onchange=()=>{F.day=dIn.value||today};tIn.onchange=()=>F.time=tIn.value;rIn.onchange=()=>F.repeat=rIn.value;
 const reset=()=>{calEdit=null;Object.assign(F,{title:"",time:"",repeat:""})};
 const add=async()=>{const t=inp.value.trim();if(!t){msg.textContent="Type what it is first.";inp.focus();return}
  const body={title:t,day:dIn.value||today,time:tIn.value||null,repeat:rIn.value,by:"dashboard"};
  try{const r=await fetch(calEdit?"/agenda/"+calEdit.id:"/agenda",{method:calEdit?"PATCH":"POST",headers:{"Content-Type":"application/json","X-Token":tok()},body:JSON.stringify(body)});
   const j=await r.json();if(r.ok){reset();calSay(j.say);calLoad()}else msg.textContent=j.detail||"Couldn't add that"}catch(e){msg.textContent="Couldn't add that"}};
 inp.onkeydown=e=>{if(e.key==="Enter")add()};
 const cells=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map(w=>el("div",{class:"calwd",text:w}));
 for(let i=0;i<42;i++){const d=new Date(start);d.setDate(start.getDate()+i);const k=isoD(d),evs=by[k]||[];
  const c=el("div",{class:"calday"+(d.getMonth()!==calMonth.getMonth()?" out":"")+(k===today?" today":"")+(k===F.day?" sel":""),title:"Add something on this day",
   on:()=>{F.day=k;calPaint();const i=calp.querySelector(".caladd input");i&&i.focus()}},el("b",{text:String(d.getDate())}));
  evs.slice(0,3).forEach(e=>c.appendChild(el("div",{class:"calev"+(e.kind==="reminder"?" reminder":""),title:(e.time?e.time+" ":"")+e.title},e.title,e.time?el("small",{text:e.time}):null)));   // the title first: cells are narrow
  if(evs.length>3)c.appendChild(el("div",{class:"calmore",text:"+"+(evs.length-3)+" more"}));
  cells.push(c)}
 const list=el("div",{class:"calup"});let last=null;
 if(!up.events.length)list.appendChild(el("div",{class:"d",text:"Nothing in the next three weeks."}));
 for(const e of up.events){if(e.day!==last){last=e.day;list.appendChild(el("div",{class:"d",text:calHdr(e.day,up.today)}))}
  const row=el("div",{class:"e"+(calEdit&&calEdit.id===e.id?" editing":"")},el("small",{text:e.time||(e.kind==="reminder"?"🍵":"")}),
   el("span",{text:e.title+(e.repeat?" 🔁":""),title:e.id!=null?"Tap to change "+e.title:e.title,
    on:e.id==null?null:()=>{calEdit=e;Object.assign(F,{title:e.title,day:e.start||e.day,time:e.time||"",repeat:e.repeat||""});calPaint()}}));
  if(e.id!=null){const b=el("button",{"aria-label":"Remove "+e.title,text:calSure===e.id?"Remove?":"✕",class:calSure===e.id?"sure":""});
   b.onclick=async()=>{if(calSure!==e.id){calSure=e.id;calPaint();setTimeout(()=>{if(calSure===e.id){calSure=null;calPaint()}},4000);return}   // a second tap removes
    calSure=null;if(calEdit&&calEdit.id===e.id)reset();try{await fetch("/agenda/"+e.id,{method:"DELETE",headers:{"X-Token":tok()}})}catch(x){}calLoad()};row.appendChild(b)}
  list.appendChild(row)}
 calp.textContent="";
 calp.append(el("div",{class:"calhd"},el("button",{"aria-label":"Previous month",on:()=>calShift(-1),text:"‹"}),
   el("h2",{text:calMonth.toLocaleDateString("en-GB",{month:"long",year:"numeric"})}),
   el("button",{on:()=>{calMonth=new Date();calMonth.setDate(1);calLoad()},text:"Today"}),
   el("button",{"aria-label":"Next month",on:()=>calShift(1),text:"›"}),el("button",{"aria-label":"Close the calendar",on:closeCal,text:"✕"})),
  el("div",{class:"calgrid",style:"grid-template-rows:auto repeat(6,minmax(0,1fr))"},...cells),
  el("div",{class:"calside"},el("h3",{text:"Coming up"}),list,...calBatches(),
   el("div",{class:"caladd"},el("h3",{text:calEdit?"Change "+calEdit.title:"Add to the calendar"}),inp,el("div",{class:"r"},dIn,tIn),
    el("div",{class:"r"},rIn,el("button",{on:add,text:calEdit?"Save":"Add"}),calEdit?el("button",{class:"x",on:()=>{reset();calPaint()},text:"Cancel"}):null)),msg))}
// batch reminders (reminders.py: kombucha): where each stands, "Made it today" starts the countdown, "Stop" ends the reminders
function calSay(t){calMsg=t;clearTimeout(calMsgT);calMsgT=setTimeout(()=>{calMsg="";calPaint()},8000)}
function calBatches(){return calBatchList.map(b=>{const n=b.name[0].toUpperCase()+b.name.slice(1),dd=s=>fromIso(s).toLocaleDateString("en-GB",{weekday:"short",day:"numeric",month:"short"});
 const go=async(action,k)=>{if(k&&calSure!==k){calSure=k;calPaint();setTimeout(()=>{if(calSure===k){calSure=null;calPaint()}},4000);return}calSure=null;
  try{const r=await fetch("/reminders/"+b.key,{method:"POST",headers:{"Content-Type":"application/json","X-Token":tok()},body:JSON.stringify({action,by:"dashboard"})});
   const j=await r.json();calSay(r.ok?j.say:(j.detail||"Couldn't do that"))}catch(e){calSay("Couldn't do that")}calLoad()};
 const sk="stop:"+b.key;
 return el("div",{class:"calbatch"},el("span",{text:"🍵 "+(b.started?n+": started "+dd(b.started)+(b.due?", ready now":", ready "+dd(b.due_on)):"No "+b.name+" batch going")}),
  el("button",{on:()=>go("made"),text:"Made it today"}),b.started?el("button",{class:calSure===sk?"sure":"",on:()=>go("stop",sk),text:calSure===sk?"Stop reminders?":"Stop"}):null)})}
function calShift(n){calMonth=new Date(calMonth.getFullYear(),calMonth.getMonth()+n,1);calLoad()}
function openCal(){if(isOpen)cmd({cmd:"close"});closePlayer();closeLibrary();closeAutos();if(D.mapOpen&&D.showMap)D.showMap(false);
 if(!calOpen){calOpen=true;calMonth=new Date();calMonth.setDate(1);calp.hidden=false;document.body.classList.add("calopen");D.wake&&D.wake();calLoad()}}
function closeCal(){if(!calOpen)return;calOpen=false;calp.hidden=true;calp.textContent="";calData=null;calEdit=null;calForm={title:"",day:"",time:"",repeat:""};document.body.classList.remove("calopen");D.mapResize&&D.mapResize()}
window.openCal=openCal;window.closeCal=closeCal;
new MutationObserver(()=>{if(calOpen&&["navopen","playeropen","libopen","autoopen","ytwopen","mapopen","listsopen"].some(c=>document.body.classList.contains(c)))closeCal()})
 .observe(document.body,{attributes:true,attributeFilter:["class"]});   // one overlay at a time
setInterval(()=>{if(calOpen){D.touch&&D.touch();if(!calp.contains(document.activeElement)&&!calEdit)calLoad()}},30000);
const todayH=Q("#todaypanel h3");if(todayH){todayH.style.cursor="pointer";todayH.title="Open the calendar";todayH.onclick=openCal}
const calendarActions=()=>[
 {id:"calendar.show",label:"Show the calendar",done:"Here's the calendar.",phrases:["show the calendar","show my calendar","open the calendar","show the agenda","calendar"],
  keywords:["calendar","agenda","month","diary"],available:()=>!calOpen,why:"it's already open",run:openCal},
 {id:"calendar.close",label:"Close the calendar",done:"Closed the calendar.",phrases:["close the calendar","hide the calendar"],keywords:["calendar","agenda"],available:()=>calOpen,why:"the calendar isn't open",run:closeCal},
 {id:"calendar.next_month",label:"Show next month on the calendar",done:"Next month.",phrases:["next month","show next month"],keywords:["month","next","calendar"],available:()=>calOpen,why:"the calendar isn't open",run:()=>calShift(1)},
 {id:"calendar.prev_month",label:"Show last month on the calendar",done:"Last month.",phrases:["previous month","last month","show last month"],keywords:["month","previous","last","calendar"],available:()=>calOpen,why:"the calendar isn't open",run:()=>calShift(-1)}];

// ================= lists by hand: shopping, todo, any list (lists.py; a tap on a list in Today, the menu, "show the lists") =================
document.head.insertAdjacentHTML("beforeend",`<style>
body.listsopen #chatpanel,body.listsopen #mappanel,body.listsopen #wxpanel{display:none}
#lstpanel{grid-column:2/4;grid-row:1/3;padding:18px 20px;display:grid;grid-template-columns:240px minmax(0,1fr);grid-template-rows:auto minmax(0,1fr);gap:14px 18px;min-height:0}#lstpanel[hidden]{display:none!important}
.lsthd{grid-column:1/3;display:flex;align-items:center;gap:10px}.lsthd h2{margin:0;font-size:26px;flex:1}
#lstpanel button{background:var(--chip);color:var(--tx);border:0;border-radius:14px;min-height:48px;padding:0 16px;font:inherit;font-size:17px;cursor:pointer}
#lstpanel button.go{background:var(--acc);color:var(--acc2);font-weight:700}#lstpanel button.sure{background:var(--bad);color:#fff}
.lstnames{display:flex;flex-direction:column;gap:8px;overflow:auto;min-height:0}
.lstnames button{text-align:left;display:flex;align-items:center;gap:8px}.lstnames button span{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lstnames button.on{outline:2px solid var(--acc);background:rgba(255,138,61,.12)}.lstnames small{color:var(--mut)}
.lstmain{display:flex;flex-direction:column;gap:10px;min-height:0}
.lstadd{display:flex;gap:8px}.lstadd input,.lstnew input,.lstitem input{flex:1;min-width:0;background:var(--chip);border:1px solid var(--line);color:var(--tx);border-radius:14px;padding:12px 14px;font:inherit;font-size:18px}
.lstitems{overflow:auto;flex:1;min-height:0;display:flex;flex-direction:column;gap:6px}
.lstitem{display:flex;align-items:center;gap:8px;background:rgba(255,255,255,.035);border:1px solid var(--line);border-radius:14px;padding:4px 6px 4px 12px}
.lstitem .t{flex:1;min-width:0;font-size:19px;padding:10px 4px;cursor:pointer;display:flex;align-items:center;gap:12px}
.lstitem .t b{width:28px;height:28px;border-radius:8px;border:2px solid var(--mut);display:grid;place-items:center;flex:none;font-size:18px}
.lstitem.done .t span{text-decoration:line-through;color:var(--mut)}.lstitem.done .t b{background:var(--ok);border-color:var(--ok);color:#06210f}
.lstitem select{background:var(--chip);color:var(--tx);border:0;border-radius:12px;min-height:44px;font:inherit;font-size:15px;max-width:150px}
#lstpanel .lstitem button{min-height:44px;min-width:48px;padding:0 10px;background:none;color:var(--mut);font-size:19px}
#lstpanel .lstitem button.sure{background:var(--bad);color:#fff;font-size:15px}
.lstfoot{display:flex;gap:8px;flex-wrap:wrap}.lstmsg{font-size:14px;color:var(--mut);min-height:18px}
.lstnew{display:flex;gap:6px}.lstnew input{font-size:16px;padding:10px 12px}
@media(max-width:1000px){#lstpanel{grid-column:1;grid-row:auto;min-height:85vh;grid-template-columns:1fr}.lsthd{grid-column:1}}
</style>`);
const lstp=el("div",{class:"panel",id:"lstpanel"});lstp.hidden=true;(Q("#grid")||document.body).appendChild(lstp);
let lstOpen=false,lstData=null,lstSel="shopping",lstSure=null,lstSureT=0,lstEdit=null,lstMsgT=0,lstRefocus=false;
const lstIcon=n=>n==="shopping"?"🛒":n==="todo"?"✅":"📝";
const lstApi=(method,path,body)=>fetch(path,{method,headers:{"Content-Type":"application/json","X-Token":tok()},body:body?JSON.stringify(body):undefined})
 .then(async r=>{const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||"Couldn't do that");return j});
const lstSay=t=>{const m=lstp.querySelector(".lstmsg");if(!m)return;m.textContent=t||"";clearTimeout(lstMsgT);if(t)lstMsgT=setTimeout(()=>{m.textContent=""},6000)};
const lstPath=n=>"/lists/"+encodeURIComponent(n);
// a destructive button asks once: the first tap turns it red ("Sure?"), a second within 4 s does it
function lstConfirm(key,f){if(lstSure!==key){lstSure=key;lstPaint();clearTimeout(lstSureT);lstSureT=setTimeout(()=>{lstSure=null;lstPaint()},4000);return}lstSure=null;f()}
async function lstLoad(){try{lstData=(await lstApi("GET","/lists")).lists||{};lstPaint()}catch(e){}}
async function lstDo(p,after){try{const j=await p;if(after)lstSay(after(j))}catch(e){lstSay(e.message)}lstLoad();window.loadToday&&window.loadToday()}
function lstPaint(){if(!lstOpen||!lstData)return;
 const names=Object.keys(lstData).sort((a,b)=>a==="shopping"?-1:b==="shopping"?1:a==="todo"?-1:b==="todo"?1:a.localeCompare(b));
 if(!names.includes(lstSel))lstSel=names[0]||"shopping";
 const items=lstData[lstSel]||[],open=items.filter(i=>!i.done),done=items.filter(i=>i.done);
 const side=el("div",{class:"lstnames"});
 for(const n of names){const c=(lstData[n]||[]).filter(i=>!i.done).length;
  side.appendChild(el("button",{class:n===lstSel?"on":"",on:()=>{lstSel=n;lstEdit=null;lstPaint()}},lstIcon(n)+" ",el("span",{text:n}),el("small",{text:String(c)})))}
 const nin=el("input",{placeholder:"New list…",autocomplete:"off","aria-label":"Name of a new list"});
 const mk=()=>{const n=nin.value.trim();if(!n)return;lstDo(lstApi("POST",lstPath(n)).then(j=>{lstSel=j.list;return j}),j=>j.created?"Made the "+j.list+" list.":"There's already a "+j.list+" list.")};
 nin.onkeydown=e=>{if(e.key==="Enter")mk()};side.appendChild(el("div",{class:"lstnew"},nin,el("button",{on:mk,text:"＋"})));
 const inp=el("input",{placeholder:"Add to "+lstSel+"…",autocomplete:"off","aria-label":"Add to the "+lstSel+" list"});
 const add=()=>{const t=inp.value.trim();if(!t)return;inp.value="";lstRefocus=true;   // the keyboard stays up for the next one
  lstDo(lstApi("POST",lstPath(lstSel)+"/items",{items:t.split(/\s*,\s*/).filter(Boolean),by:"dashboard"}),j=>j.added.length?"Added "+j.added.join(", ")+".":"Already on the list.")};
 inp.onkeydown=e=>{if(e.key==="Enter")add()};
 const box=el("div",{class:"lstitems"});
 if(!items.length)box.appendChild(el("div",{class:"lstmsg",text:"Nothing on the "+lstSel+" list."}));
 for(const i of[...open,...done]){
  const row=el("div",{class:"lstitem"+(i.done?" done":"")});
  if(lstEdit===i.id){const ed=el("input",{"aria-label":"Change "+i.text});ed.value=i.text;
   const save=()=>{const t=ed.value.trim();lstEdit=null;if(!t||t===i.text){lstPaint();return}lstDo(lstApi("PATCH",lstPath(lstSel)+"/items/"+i.id,{text:t}))};
   ed.onkeydown=e=>{if(e.key==="Enter")save();if(e.key==="Escape"){lstEdit=null;lstPaint()}};
   row.append(ed,el("button",{class:"go",on:save,text:"Save"}),el("button",{on:()=>{lstEdit=null;lstPaint()},text:"✕"}));box.appendChild(row);setTimeout(()=>ed.focus(),0);continue}
  row.appendChild(el("div",{class:"t",role:"button","aria-label":(i.done?"Untick ":"Tick off ")+i.text,on:()=>lstDo(lstApi("PATCH",lstPath(lstSel)+"/items/"+i.id,{done:!i.done}))},
   el("b",{text:i.done?"✓":""}),el("span",{text:i.text})));
  const others=names.filter(n=>n!==lstSel);
  if(others.length){const mv=el("select",{"aria-label":"Move "+i.text+" to another list"},el("option",{value:"",text:"Move to…"}),...others.map(n=>el("option",{value:n,text:lstIcon(n)+" "+n})));
   mv.onchange=()=>{if(mv.value)lstDo(lstApi("PATCH",lstPath(lstSel)+"/items/"+i.id,{list:mv.value}),j=>"Moved "+i.text+" to "+j.item.list+".")};row.appendChild(mv)}
  row.appendChild(el("button",{"aria-label":"Change "+i.text,on:()=>{lstEdit=i.id;lstPaint()},text:"✎"}));
  const k="i"+i.id;row.appendChild(el("button",{"aria-label":"Remove "+i.text,class:lstSure===k?"sure":"",text:lstSure===k?"Remove?":"🗑",
   on:()=>lstConfirm(k,()=>lstDo(lstApi("DELETE",lstPath(lstSel)+"/items/"+i.id),()=>"Removed "+i.text+"."))}));
  box.appendChild(row)}
 const foot=el("div",{class:"lstfoot"});
 if(done.length)foot.appendChild(el("button",{on:()=>lstDo(lstApi("DELETE",lstPath(lstSel)+"/done"),j=>"Cleared "+j.removed+" ticked."),text:"Clear ticked ("+done.length+")"}));
 foot.appendChild(el("button",{on:()=>{const n=prompt("New name for the "+lstSel+" list",lstSel);if(n&&n.trim())lstDo(lstApi("PATCH",lstPath(lstSel),{name:n.trim()}).then(j=>{lstSel=j.list;return j}),j=>"Renamed it "+j.list+".")},text:"✎ Rename list"}));
 const dk="L"+lstSel;foot.appendChild(el("button",{class:lstSure===dk?"sure":"",text:lstSure===dk?"Delete "+lstSel+" and its "+items.length+" items?":"🗑 Delete list",
  on:()=>lstConfirm(dk,()=>lstDo(lstApi("DELETE",lstPath(lstSel)),j=>"Deleted the "+j.deleted+" list."))}));
 lstp.textContent="";
 lstp.append(el("div",{class:"lsthd"},el("h2",{text:"Lists"}),el("button",{"aria-label":"Close the lists",on:closeLists,text:"✕"})),side,
  el("div",{class:"lstmain"},el("div",{class:"lstadd"},inp,el("button",{class:"go",on:add,text:"Add"})),el("div",{class:"lstmsg"}),box,foot));
 if(lstRefocus){lstRefocus=false;inp.focus()}}
function openLists(name){if(isOpen)cmd({cmd:"close"});closePlayer();closeLibrary();closeAutos();closeCal();if(D.mapOpen&&D.showMap)D.showMap(false);
 if(name)lstSel=name;lstEdit=null;
 if(!lstOpen){lstOpen=true;lstp.hidden=false;document.body.classList.add("listsopen");D.wake&&D.wake()}lstLoad()}
function closeLists(){if(!lstOpen)return;lstOpen=false;lstp.hidden=true;lstp.textContent="";lstData=null;document.body.classList.remove("listsopen");D.mapResize&&D.mapResize()}
window.openLists=openLists;window.closeLists=closeLists;
new MutationObserver(()=>{if(lstOpen&&["navopen","playeropen","libopen","autoopen","ytwopen","mapopen","calopen"].some(c=>document.body.classList.contains(c)))closeLists()})
 .observe(document.body,{attributes:true,attributeFilter:["class"]});
setInterval(()=>{if(lstOpen){D.touch&&D.touch();if(!lstp.contains(document.activeElement)&&lstEdit==null)lstLoad()}},20000);
const listsActions=()=>[
 {id:"lists.show",label:"Show the lists",done:"Here are the lists.",phrases:["show the lists","show my lists","open the lists","show the shopping list","show the todo list","edit the lists"],
  keywords:["lists","list","shopping","todo"],available:()=>!lstOpen,why:"they're already open",run:()=>openLists()},
 {id:"lists.close",label:"Close the lists",done:"Closed the lists.",phrases:["close the lists","hide the lists","close the list"],keywords:["lists","list"],available:()=>lstOpen,why:"the lists aren't open",run:closeLists}];

// ================= the guide: Karu by buttons, and what he can do with its switches (guide.html, in a frame) =================
document.head.insertAdjacentHTML("beforeend",`<style>
#guidep{position:fixed;inset:0;z-index:70;background:rgba(5,7,12,.72);display:none;align-items:center;justify-content:center}
#guidep.open{display:flex}
#guidep .box{position:relative;width:min(760px,96vw);height:min(900px,94vh);border-radius:22px;overflow:hidden;border:1px solid var(--line);box-shadow:0 20px 80px rgba(0,0,0,.6);background:var(--bg)}
#guidep iframe{width:100%;height:100%;border:0;display:block}
#guidep .gx{position:absolute;top:-2px;right:-2px;z-index:2;background:var(--chip);color:var(--tx);border:1px solid var(--line);border-radius:0 0 0 14px;width:44px;height:40px;font-size:18px;cursor:pointer}
</style>`);
const guidep=el("div",{id:"guidep"});document.body.append(guidep);
function closeGuide(){guidep.classList.remove("open");guidep.textContent=""}
function openGuide(tab){guidep.textContent="";
 guidep.append(el("div",{class:"box"},el("button",{class:"gx","aria-label":"Close",on:closeGuide,text:"✕"}),el("iframe",{src:"/guide"+(tab==="f"?"?tab=f":""),title:"Karu guide",allow:"microphone"})));
 guidep.classList.add("open")}
guidep.addEventListener("click",e=>{if(e.target===guidep)closeGuide()});
window.openGuide=openGuide;

// ================= app menu: slides in from the left edge (mouse at the edge, the ☰ tab, or "open the menu") =================
document.head.insertAdjacentHTML("beforeend",`<style>
#menuzone{position:fixed;left:0;top:0;bottom:0;width:10px;z-index:58}
#menutab{position:fixed;left:0;top:50%;transform:translate(-4px,-50%);z-index:58;background:var(--chip);color:var(--tx);border:1px solid var(--line);border-left:0;
 border-radius:0 14px 14px 0;width:30px;height:64px;font-size:18px;cursor:pointer;opacity:.35;transition:opacity .3s,transform .3s}
#menutab:hover,body.mousemoved #menutab{opacity:.9;transform:translate(0,-50%)}body.menuopen #menutab{opacity:0;pointer-events:none}
#appmenu{position:fixed;left:0;top:0;bottom:0;width:320px;max-width:86vw;z-index:59;padding:16px 16px;display:flex;flex-direction:column;gap:10px;overflow:auto;
 background:rgba(16,19,28,.94);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);border-right:1px solid var(--line);box-shadow:8px 0 40px rgba(0,0,0,.45);
 transform:translateX(-105%);transition:transform .25s ease;visibility:hidden}
body.menuopen #appmenu{transform:none;visibility:visible}
#appmenu h2{margin:0;font-size:22px;display:flex;align-items:center;gap:8px}#appmenu h2 span{flex:1}
#appmenu h4{margin:6px 0 -4px;font-size:12px;color:var(--mut);text-transform:uppercase;letter-spacing:.1em}
#appmenu .msearch{display:flex;flex-direction:column;gap:6px}
#appmenu .msearch input{background:var(--chip);border:1px solid var(--line);color:var(--tx);border-radius:12px;padding:11px 12px;font:inherit;font-size:16px}
#appmenu .msearch div{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}#appmenu .msearch button{justify-content:center;padding:8px 4px;font-size:14px;gap:5px}
#appmenu .mgrid{display:grid;grid-template-columns:1fr 1fr;gap:6px}#appmenu .mgrid.three{grid-template-columns:repeat(3,minmax(0,1fr))}
#appmenu .mgrid.three button{flex-direction:column;gap:2px;text-align:center;padding:7px 4px;font-size:13px}#appmenu button small{display:block;color:var(--mut);font-size:11.5px}
#appmenu button{background:var(--chip);color:var(--tx);border:1px solid transparent;border-radius:14px;padding:8px 10px;font:inherit;font-size:14.5px;cursor:pointer;
 display:flex;align-items:center;gap:8px;text-align:left;min-height:40px;line-height:1.2}
#appmenu button:hover,#appmenu button:focus-visible{border-color:var(--acc);outline:0}
#appmenu button .i{font-size:20px;width:24px;text-align:center;flex:none}
#appmenu .mixes{display:flex;flex-wrap:wrap;gap:5px}#appmenu .mixes button{min-height:30px;padding:5px 10px;font-size:13px;border-radius:999px}
#appmenu .mx{background:none;border:0;min-height:0;padding:4px 8px;font-size:18px;color:var(--mut)}
#appmenu .mnote{font-size:13px;color:var(--mut);min-height:16px}
</style>`);
const mzone=el("div",{id:"menuzone"}),mtab=el("button",{id:"menutab","aria-label":"Open the menu",text:"☰"}),amenu=el("nav",{id:"appmenu","aria-label":"Menu"});
document.body.append(mzone,mtab,amenu);
let menuOpen=false,menuT=0,mmT=0,mixCache=null;
const mnote=el("div",{class:"mnote"}),mq=el("input",{type:"search",placeholder:"Search…",autocomplete:"off","aria-label":"What to search for"});
const mDo=f=>()=>{closeMenu();setTimeout(f,60)};   // close first, so the opened view gets the screen
const mBtn=(icon,label,f)=>el("button",{on:mDo(f)},el("span",{class:"i",text:icon}),label);
// the old top-right buttons (hidden now, see dash.html #top): their state as they'd show it, and a tap on them
const mState=(sel,icon)=>{const c=Q(sel);return c?c.textContent.replace(icon,"").trim():""};
const tapChip=sel=>()=>{const c=Q(sel);if(c)c.click()};
const mToggle=(icon,label,st,sel)=>el("button",{on:mDo(tapChip(sel)),title:label+": "+st},el("span",{class:"i",text:icon}),label,el("small",{text:st}));
const mSearch=kind=>()=>{const q=mq.value.trim();if(!q){mnote.textContent="Type what to look for first.";mq.focus();return}
 mq.value="";mnote.textContent="";closeMenu();cmd({cmd:kind,query:q})};   // the navigator: web results, a recipe, YouTube videos
mq.onkeydown=e=>{if(e.key==="Enter")mSearch("search_web")()};
const mixBox=el("div",{class:"mixes"});
async function loadMixes(){if(mixCache&&Date.now()-mixCache.t<600000)return paintMixes();
 try{const r=await fetch("/music/playlists",{headers:{"X-Token":tok()}});if(!r.ok)return;
  mixCache={t:Date.now(),list:(await r.json()).playlists.filter(p=>/\bmix$/i.test(p.name))};paintMixes()}catch(e){}}
function paintMixes(){mixBox.textContent="";for(const p of mixCache.list)mixBox.appendChild(el("button",{on:mDo(()=>D.mcmd({cmd:"play_playlist",id:p.id})),text:p.name.replace(/ mix$/i,"")}))}
function buildMenu(){amenu.textContent="";
 amenu.append(el("h2",{},el("span",{text:"🐻 Menu"}),el("button",{class:"mx","aria-label":"Close the menu",on:closeMenu,text:"✕"})),
  el("div",{class:"msearch"},mq,el("div",{},el("button",{on:mSearch("search_web")},el("span",{class:"i",text:"🔎"}),"Web"),
   el("button",{on:mSearch("recipe")},el("span",{class:"i",text:"🍳"}),"Recipe"),el("button",{on:mSearch("video")},el("span",{class:"i",text:"📺"}),"YouTube"))),mnote,
  el("h4",{text:"Home"}),
  el("div",{class:"mgrid"},mBtn("🧭","Buttons",()=>openGuide("b")),mBtn("📖","What Karu can do",()=>openGuide("f")),
   mBtn("📅","Calendar",openCal),mBtn("🛒","Lists",()=>openLists()),mBtn("🗺️","Family map",()=>UI.run("map.show")),
   mBtn("🌦️","Forecast",()=>UI.run("weather.days")),mBtn("⚙️","Automations",openAutos),
   mBtn("⊞","All apps",()=>window.Shell&&window.Shell.launcher(true)),mBtn("🔧","Settings",()=>Q("#setchip")&&Q("#setchip").click())),
  el("h4",{text:"Music"}),
  el("div",{class:"mgrid"},mBtn("🎵","Player",openPlayer),mBtn("💿","Library",()=>openLibrary()),
   mBtn("📻","Radio "+(window.PERSONA&&PERSONA.name||"Karu"),()=>D.mcmd({cmd:"radio"})),mBtn("❤️","Favourites",()=>D.mcmd({cmd:"favourites"})),
   mBtn("🔀","Shuffle all",()=>D.mcmd({cmd:"shuffle"})),mBtn("⏯️","Play / pause",()=>D.mcmd({cmd:"toggle"}))),
  mixBox,
  el("h4",{text:"Screen"}),
  el("div",{class:"mgrid"},mBtn("⛶","Fullscreen",()=>UI.run(D.fullscreen?"app.fullscreen_off":"app.fullscreen_on")),
   mBtn(D.muted?"🔊":"🔇",D.muted?"Unmute voice":"Mute voice",()=>UI.run(D.muted?"app.unmute":"app.mute")),
   mBtn("😴","Screen off",()=>UI.run("app.sleep_screen")),mBtn("🔄","Reload page",()=>location.reload())),
  el("h4",{text:"Camera & voice"}),
  el("div",{class:"mgrid three"},mToggle("🎥","Camera",mState("#camchip","🎥"),"#camchip"),   // a tap holds it on for 15 minutes (see camctl.js)
   mToggle("👂","Wake word",mState("#earchip","👂")||"on","#earchip"),
   mToggle(gv("greet")==="0"?"🔇":"👋","Greeting",gv("greet")==="0"?"off":"on","#sndchip")));
 if(mixCache)paintMixes()}
function openMenu(){clearTimeout(menuT);const st=Q("#start");if(menuOpen||(st&&!st.classList.contains("gone")))return;   // not before Start
 menuOpen=true;buildMenu();loadMixes();document.body.classList.add("menuopen");D.wake&&D.wake();D.touch&&D.touch()}
function closeMenu(){clearTimeout(menuT);if(!menuOpen)return;menuOpen=false;document.body.classList.remove("menuopen");if(document.activeElement===mq)mq.blur()}
mzone.onmouseenter=()=>{menuT=setTimeout(openMenu,120)};mzone.onmouseleave=()=>{if(!menuOpen)clearTimeout(menuT)};   // a brush past the edge doesn't open it
mtab.onclick=openMenu;
amenu.onmouseleave=()=>{if(document.activeElement!==mq)menuT=setTimeout(closeMenu,700)};amenu.onmouseenter=()=>clearTimeout(menuT);
document.addEventListener("pointerdown",e=>{if(menuOpen&&!amenu.contains(e.target)&&e.target!==mtab&&e.target!==mzone)closeMenu()});
document.addEventListener("keydown",e=>{if(e.key==="Escape")closeMenu()});
document.addEventListener("mousemove",()=>{document.body.classList.add("mousemoved");clearTimeout(mmT);mmT=setTimeout(()=>document.body.classList.remove("mousemoved"),3000)},{passive:true});
setInterval(()=>{if(menuOpen&&D.touch)D.touch()},5000);
window.openMenu=openMenu;window.closeMenu=closeMenu;
const menuActions=()=>[
 {id:"menu.show",label:"Open the menu",done:"Here's the menu.",phrases:["open the menu","show the menu","menu","show me the menu"],keywords:["menu"],available:()=>!menuOpen,why:"it's already open",run:openMenu},
 {id:"menu.close",label:"Close the menu",done:"Closed the menu.",phrases:["close the menu","hide the menu"],keywords:["menu","close"],available:()=>menuOpen,why:"the menu isn't open",run:closeMenu}];

// ================= dashboard inbox: ui, say, wake, toast and camera events from the server =================
let ibBoot=null,ibLast=null;
function onEvent(e){const p=e.payload||{};
 if(e.type==="ui"){const old={player_open:"music.expand",player_close:"music.collapse",lyrics_on:"music.lyrics_show",lyrics_off:"music.lyrics_hide"};
  UI.run(old[p.action]||p.action,p.args||{})}
 else if(e.type==="say"&&typeof p.text==="string"){const t=p.text.slice(0,600);   // Piper path: dash.html's wrapper ducks the music
  if(D.wake)D.wake();if(D.excite)D.excite(Math.min(9000,2500+t.length*70));
  if(D.muted||!window.piperSpeak)autoToast("🔇 "+t);else window.piperSpeak(t)}
 else if(e.type==="wake"){if(D.wake)D.wake();if(D.excite)D.excite(3000)}
 else if(e.type==="toast"&&typeof p.text==="string")autoToast(p.text.slice(0,200));
 else if(e.type==="camera"&&D.camera)D.camera(p)
 else if(e.type==="youtube")ytwHandle(p)}
let reloadEl=null;
function reloadBar(on){
 if(!on){if(reloadEl){reloadEl.remove();reloadEl=null}return}
 if(reloadEl)return;const b=reloadEl=el("button",{id:"reloadbar",text:"This dashboard page is out of date: tap to reload",on:()=>location.reload()});
 b.style.cssText="position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:80;border:0;border-radius:999px;padding:12px 20px;font:inherit;font-weight:700;background:var(--bad);color:#fff;cursor:pointer";
 document.body.appendChild(b)}
async function inboxPoll(){const st=Q("#start");if(!tok()||(st&&!st.classList.contains("gone")))return;   // only after Start
 try{const q=[];if(ibLast!=null)q.push("since="+ibLast);if(D.pageVersion)q.push("v="+encodeURIComponent(D.pageVersion));   // v: the reload handshake
  const r=await fetch("/dash/inbox"+(q.length?"?"+q.join("&"):""),{headers:{"X-Token":tok()}});if(!r.ok)return;const d=await r.json();
  if(D.fromInbox)D.fromInbox(d);   // the server's current camera request, applied on every poll (a reloaded page resumes at once)
  reloadBar(!!d.reload_needed);
  if(d.boot!==ibBoot){const first=ibBoot===null;ibBoot=d.boot;ibLast=first?d.last:0;if(first)return}   // restart: ids begin again
  for(const e of d.events||[]){if(e.id>ibLast){ibLast=e.id;onEvent(e)}}}catch(e){}}
setInterval(()=>{if(!document.hidden)inboxPoll()},1000);

// ================= YouTube: compact widget ("#yt") + expanded panel (plays only on the dashboard) =================
// Reached through ctx.dashboard.play_youtube() / ctx.music.stop() (a "youtube" dash/push event, see inbox.py and
// onEvent() above) and from the YouTube tab's "Play now" (youtube.js, same event, posted directly). A single
// video embeds as itself; a playlist embeds as "videoseries?list=..." so the real YouTube player handles next/
// previous/auto-advance -- no need to fetch or track the playlist's items here. Separate from the navigator's
// own video view above (that one plays search results from voice/chat); kept apart so neither can regress the
// other. Reports what it's doing back to the server (youtube_state) so ctx.music.is_playing() can see it.
const YTW_ORIGIN="https://www.youtube-nocookie.com";
let ytwFrame=null,ytwPanelOpen=false,ytwVideoId=null,ytwPlaylistId=null,ytwTitle=null,ytwPlaying=false,ytwCtlSeq=0,ytwVol=100,ytwSw=null,ytwAutoplayT=0,ytwNavPlaying=false;
const ytw=Q("#yt");
document.head.insertAdjacentHTML("beforeend",`<style>
body.ytwopen #chatpanel,body.ytwopen #mappanel,body.ytwopen #wxpanel{display:none}
#ytwpanel{grid-column:2/4;grid-row:1/3;padding:0;position:relative;overflow:hidden;display:flex;flex-direction:column}
#ytwpanel[hidden]{display:none!important}
.ytwbar{display:flex;align-items:center;gap:10px;padding:12px;border-bottom:1px solid var(--line)}
.ytwbar .t{flex:1;min-width:0;font-weight:700;font-size:20px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ytwb{background:var(--chip);color:var(--tx);border:0;border-radius:999px;min-height:56px;padding:0 22px;font:inherit;font-size:18px;cursor:pointer;flex:none}
.ytwb.big{background:var(--acc);color:var(--acc2);font-weight:700}
.ytwbody{flex:1;min-height:0;padding:16px;display:flex;flex-direction:column;gap:14px}
.ytwvwrap{position:relative;flex:1;min-height:0;background:#000;border-radius:16px;overflow:hidden}
.ytwvwrap iframe{width:100%;height:100%;border:0;display:block}
.ytwerr{position:absolute;inset:0;display:grid;place-content:center;justify-items:center;gap:16px;text-align:center;background:#000e;font-size:21px;padding:20px;color:#fff}
.ytwerr[hidden]{display:none}
.ytwctl{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
</style>`);
// The panel's skeleton is built once and updated in place (text/attributes only); only ytwFrame itself is ever
// replaced (loading a genuinely different video/playlist). Rebuilding the whole panel on every open/close would
// detach and reattach the iframe, which risks the embedded player reloading (and the video restarting) for no
// reason every time the panel is opened.
const ytwPanel=document.createElement("div");ytwPanel.className="panel";ytwPanel.id="ytwpanel";ytwPanel.hidden=true;
(Q("#grid")||document.body).appendChild(ytwPanel);
const ytwWrap=el("div",{class:"ytwvwrap"}),ytwErrBox=el("div",{class:"ytwerr",hidden:""});
ytwWrap.append(ytwErrBox);
const ytwTitleEl=el("div",{class:"t",text:"YouTube"});
const ytwPrevBtn=el("button",{class:"ytwb",on:()=>ytwCmd("previousVideo"),text:"⏮ Previous",hidden:""});
const ytwPlayBtn=el("button",{class:"ytwb big",on:()=>ytwCmd(ytwPlaying?"pauseVideo":"playVideo"),text:"▶ Play"});
const ytwNextBtn=el("button",{class:"ytwb",on:()=>ytwCmd("nextVideo"),text:"Next ⏭",hidden:""});
ytwPanel.append(
 el("div",{class:"ytwbar"},ytwTitleEl,el("button",{class:"ytwb",on:()=>ytwSetOpen(false),text:"✕ Close"})),
 el("div",{class:"ytwbody"},ytwWrap,
  el("div",{class:"ytwctl"},ytwPrevBtn,ytwPlayBtn,ytwNextBtn,el("button",{class:"ytwb",on:()=>ytwStop(),text:"⏹ Stop"}))));
function ytwUpdatePanel(){
 const title=ytwTitle||"YouTube";
 ytwTitleEl.textContent=title;const w=Q("#yttitle");if(w)w.textContent=title;
 ytwPlayBtn.textContent=ytwPlaying?"⏸ Pause":"▶ Play";
 ytwPrevBtn.hidden=!ytwPlaylistId;ytwNextBtn.hidden=!ytwPlaylistId}
function ytwShow(on){if(ytw)ytw.hidden=!on;if(!on)ytwSetOpen(false)}
function ytwEmbedUrl(videoId,playlistId){
 const base=videoId?`/embed/${encodeURIComponent(videoId)}`:"/embed/videoseries";
 const params=["autoplay=1","rel=0","enablejsapi=1","playsinline=1","origin="+encodeURIComponent(location.origin)];
 if(playlistId)params.push("list="+encodeURIComponent(playlistId));
 return YTW_ORIGIN+base+"?"+params.join("&")}
function ytwHandle(p){
 if(p.cmd==="stop"){ytwStop();return}
 if(!p.video_id&&!p.playlist_id)return;
 ytwLoad(p.video_id||null,p.playlist_id||null)}
function ytwLoad(videoId,playlistId){
 ytwVideoId=videoId;ytwPlaylistId=playlistId;ytwTitle=null;ytwPlaying=true;ytwCtlSeq=0;
 if(D.mcmd)D.mcmd({cmd:"pause"});   // starting a video pauses Navidrome (only one thing plays at a time)
 ytwShow(true);ytwUpdatePanel();
 if(ytwFrame)ytwFrame.remove();   // a genuinely new video/playlist: the old iframe really is going away
 ytwFrame=el("iframe",{class:"ytwvid",allow:"autoplay; encrypted-media; fullscreen",allowfullscreen:"",referrerpolicy:"strict-origin-when-cross-origin",title:"YouTube"});
 ytwFrame.addEventListener("load",()=>ytwPost({event:"listening",id:1,channel:"widget"}));
 ytwFrame.src=ytwEmbedUrl(videoId,playlistId);
 ytwWrap.insertBefore(ytwFrame,ytwErrBox);   // attached whether or not the panel is open: it must load and play either way
 ytwErrShow(false);
 clearTimeout(ytwAutoplayT);ytwAutoplayT=setTimeout(()=>{if(!ytwPlaying){autoToast("📺 YouTube: autoplay blocked, tap to play");if(!ytwPanelOpen)ytwSetOpen(true);ytwErrShow(true,"blocked")}},3000);
 ytwReport()}
function ytwStop(){
 if(!ytwVideoId&&!ytwPlaylistId)return;
 ytwPost({event:"command",func:"pauseVideo",args:[],id:1,channel:"widget"});
 ytwVideoId=null;ytwPlaylistId=null;ytwTitle=null;ytwPlaying=false;
 if(ytwFrame){ytwFrame.remove();ytwFrame=null}
 ytwShow(false);ytwUpdatePanel();ytwReport()}
function ytwPost(o){try{ytwFrame&&ytwFrame.contentWindow&&ytwFrame.contentWindow.postMessage(JSON.stringify(o),YTW_ORIGIN)}catch(e){}}
function ytwCmd(func,args){ytwPost({event:"command",func,args:args||[],id:1,channel:"widget"})}
addEventListener("message",e=>{if(!ytwFrame||e.source!==ytwFrame.contentWindow||!/^https:\/\/www\.youtube(-nocookie)?\.com$/.test(e.origin))return;
 let d;try{d=typeof e.data==="string"?JSON.parse(e.data):e.data}catch(x){return}
 if(!d||typeof d!=="object")return;
 if(d.event==="infoDelivery"&&d.info){
  if(typeof d.info.volume==="number")ytwVol=d.info.volume;
  if(d.info.videoData&&d.info.videoData.title&&d.info.videoData.title!==ytwTitle){ytwTitle=d.info.videoData.title;ytwUpdatePanel()}
  if(typeof d.info.playerState==="number"){const was=ytwPlaying;ytwPlaying=d.info.playerState===1;if(was!==ytwPlaying){ytwUpdatePanel();ytwReport()}}}
 else if(d.event==="onError")ytwError(+d.info)});
function ytwErrShow(on,kind){
 if(!on){ytwErrBox.hidden=true;ytwErrBox.textContent="";return}
 ytwErrBox.textContent="";
 if(kind==="blocked"){ytwErrBox.append(el("div",{text:"Autoplay was blocked by the browser."}),
  el("button",{class:"ytwb big",on:()=>{ytwCmd("playVideo");ytwErrShow(false)},text:"▶ Tap to play"}));ytwErrBox.hidden=false;return}
 const why=kind===101||kind===150?"This video can't be played outside YouTube.":kind===100?"This video is no longer available.":
  kind===153?"YouTube refused to play the embedded video (error 153).":"This video can't be played here.";
 ytwErrBox.append(el("div",{text:why}));
 if(ytwPlaylistId)ytwErrBox.append(el("button",{class:"ytwb big",on:()=>{ytwCmd("nextVideo");ytwErrShow(false)},text:"Skip ▶"}));
 ytwErrBox.hidden=false}
function ytwError(code){ytwErrShow(true,code);if(ytwPlaylistId)ytwCmd("nextVideo")}   // playlists: skip past it automatically too
function ytwSetOpen(o){if(o===ytwPanelOpen)return;ytwPanelOpen=o;ytwPanel.hidden=!o;document.body.classList.toggle("ytwopen",o);
 if(o){closePlayer();closeLibrary();closeAutos();D.wake&&D.wake();ytwUpdatePanel()}}
addEventListener("click",e=>{if(!ytwPanelOpen)return;const t=e.target;
 if(ytwPanel.contains(t)||(ytw&&ytw.contains(t))||t.closest&&t.closest("dialog,#appwrap,#start"))return;ytwSetOpen(false)},true);
ytwPanel.addEventListener("touchstart",e=>{const t=e.touches[0];ytwSw=e.touches.length===1&&!(e.target.closest&&e.target.closest("input"))?{x:t.clientX,y:t.clientY}:null},{passive:true});
ytwPanel.addEventListener("touchend",e=>{if(!ytwSw)return;const t=e.changedTouches[0],dy=t.clientY-ytwSw.y,dx=Math.abs(t.clientX-ytwSw.x);ytwSw=null;
 if(dy>100&&dx<dy*.6)ytwSetOpen(false)},{passive:true});
const ytwToggle=()=>ytwSetOpen(!ytwPanelOpen);
for(const id of ["#ytexp","#ytcov","#yttitle"])if(Q(id))Q(id).onclick=ytwToggle;
if(Q("#ytstop"))Q("#ytstop").onclick=ytwStop;

let ytwReportT=0;
function ytwReport(){clearTimeout(ytwReportT);ytwReportT=setTimeout(async()=>{
 try{await fetch("/dash/event",{method:"POST",headers:{"Content-Type":"application/json","X-Token":tok()},
  body:JSON.stringify({type:"youtube_state",playing:ytwPlaying&&!!(ytwVideoId||ytwPlaylistId),video_id:ytwVideoId,playlist_id:ytwPlaylistId,title:ytwTitle})})}
 catch(e){}},150)}
setInterval(()=>{   // the other direction: Navidrome starting pauses YouTube (only one thing plays at a time)
 const navPlaying=!!(D.music&&D.music()&&D.music().playing);
 if(navPlaying&&!ytwNavPlaying&&ytwPlaying)ytwCmd("pauseVideo");
 ytwNavPlaying=navPlaying},1500);

// ================= screen control: everything the assistant can do on this screen =================
// UI.register(widget, actions): action = {id, label, done, phrases[], keywords[], args?, available(), why?, confirm?, run(args)}.
// The server only ever sees ids, labels, phrases, keywords and arg schemas, plus a context summary built here (never lyrics).
// A phrase that names the assistant ("mute flick") gets the current name (see persona.py / window.PERSONA)
// added alongside it automatically, so a rename doesn't mean hunting down every phrase list.
const PERSONA_NAME=((window.PERSONA&&window.PERSONA.name)||"Karu").toLowerCase();
function withName(phrases){return phrases.concat(phrases.filter(p=>p.includes("flick")).map(p=>p.replace(/flick/g,PERSONA_NAME)))}
let lastSig="",lastSent=0,sendT=0;   // declared before UI.register runs (it schedules a state report)
const UI=window.UI={actions:new Map(),
 register(widget,list){for(const a of list){if(!/^[a-z]+\.[a-z0-9_]+$/.test(a.id))continue;this.actions.set(a.id,{widget,...a})}stateSoon()},
 run(id,args){const a=this.actions.get(id)||buttonActions().find(b=>b.id===id);
  if(!a){return}
  if(!safe(()=>a.available(),false)){const w=typeof a.why==="function"?a.why():a.why;if(window.piperSpeak)window.piperSpeak("I can't do that right now"+(w?": "+w:"."));return}
  try{a.run(args||{})}catch(e){}
  stateSoon()}};
const safe=(f,d)=>{try{return f()}catch(e){return d}};
const Mus=()=>(D.music&&D.music())||{};
const hasTrack=()=>!!Mus().track;
const chatShown=()=>!isOpen&&!plOpen&&!D.appOpen&&!libOpen&&!autoOpen&&!calOpen;
const mapShown=()=>chatShown()&&!!D.mapOpen&&!!D.mapReady;
const canShowMap=()=>chatShown()&&!isOpen&&!!D.showMap;
const navMode=()=>isOpen?cur.mode:"none";
const navP=()=>(cur&&cur.payload)||{};
const count=()=>navMode()==="recipe"?(navP().others||[]).length:(navP().results||[]).length;
const navScroll=dir=>{const b=panel.querySelector(".navbody");if(b)b.scrollBy({top:dir*b.clientHeight*0.7,behavior:"smooth"})};
const chatScroll=dir=>{const m=Q("#chMsgs");if(m)m.scrollBy({top:dir*m.clientHeight*0.7,behavior:"smooth"})};
const vol=d=>{const v=Math.max(0,Math.min(100,(Mus().volume??60)+d));D.volume(v,true)};
const showFirst=fn=>{if(isOpen)cmd({cmd:"close"});closePlayer();closeLibrary();closeAutos();fn()};

if((window.KARU_HOME||{}).music)UI.register("music",[
 {id:"music.play",label:"Play the music",done:"Playing.",phrases:["play the music","resume the music","start the music","unpause the music"],keywords:["music","play","resume"],
  available:()=>hasTrack()&&!Mus().playing,why:()=>hasTrack()?"it's already playing":"nothing is queued",run:()=>D.mcmd({cmd:"resume"})},
 {id:"music.pause",label:"Pause the music",done:"Paused.",phrases:["pause the music","stop the music"],keywords:["music","pause","stop"],
  available:()=>!!Mus().playing,why:"nothing is playing",run:()=>D.mcmd({cmd:"pause"})},
 {id:"music.next",label:"Play the next song",done:"Next song.",phrases:["next song","skip this song","next track"],keywords:["next","skip","song","track"],
  available:hasTrack,why:"nothing is queued",run:()=>D.mcmd({cmd:"next"})},
 {id:"music.prev",label:"Play the previous song",done:"Previous song.",phrases:["previous song","last song","previous track"],keywords:["previous","song","track"],
  available:hasTrack,why:"nothing is queued",run:()=>D.mprev()},
 {id:"music.volume_set",label:"Set the music volume to a level",done:"Volume set.",phrases:["set the volume to {level}","volume {level}","music volume {level}"],
  keywords:["volume","loud","quiet"],args:{level:{type:"int",min:0,max:100}},available:()=>true,run:a=>D.volume(a.level,true)},
 {id:"music.volume_up",label:"Turn the music up",done:"Louder.",phrases:["turn the music up","music louder"],keywords:["volume","louder","up","music"],available:()=>true,run:()=>vol(15)},
 {id:"music.volume_down",label:"Turn the music down",done:"Quieter.",phrases:["turn the music down","music quieter"],keywords:["volume","quieter","softer","down","music"],available:()=>true,run:()=>vol(-15)},
 {id:"music.expand",label:"Expand the music player",done:"Here's the player.",
  phrases:["expand the player","enlarge the player","make the player bigger","open the player","show the player","make the cover bigger","show the big player","full screen player"],
  keywords:["player","cover","bigger","expand","enlarge"],available:()=>!(kmShown()&&KMk()&&KMk().playerOpen),why:"the player is already open",run:()=>openPlayer()},
 {id:"music.collapse",label:"Close the big music player",done:"Closing the player.",
  phrases:["close the player","minimize the player","minimise the player","make the player smaller","hide the player","shrink the player"],
  keywords:["player","smaller","minimize","minimise","shrink","collapse"],available:()=>kmShown()&&!!KMk()&&KMk().playerOpen,why:"the player isn't open",run:()=>KMk().closePlayer()},
 {id:"music.lyrics_show",label:"Show the lyrics",done:"Showing the lyrics.",phrases:["show the lyrics","show lyrics","show me the lyrics","lyrics on","put the lyrics on"],
  keywords:["lyrics","words","sing","karaoke","lyric"],available:()=>hasTrack()&&!(kmShown()&&KMk()&&KMk().lyricsOn),why:()=>hasTrack()?"they're already shown":"nothing is playing",
  run:()=>kmView(k=>k.lyrics(true))},
 {id:"music.lyrics_hide",label:"Hide the lyrics",done:"Hiding the lyrics.",phrases:["hide the lyrics","hide lyrics","lyrics off","take the lyrics away"],
  keywords:["lyrics","words","lyric"],available:()=>kmShown()&&!!KMk()&&KMk().lyricsOn,why:"the lyrics aren't shown",run:()=>KMk().lyrics(false)},
]);
UI.register("navigator",[
 {id:"nav.open_result",label:"Open result number n",done:"Opening it.",phrases:["open result {n}","open number {n}","open the {n} one","open the {n} result","show me result {n}","open {n}"],
  keywords:["open","result","number","first","second","third","fourth","fifth","recipe","card"],args:()=>({n:{type:"int",min:1,max:Math.max(1,count())}}),
  available:()=>(navMode()==="results"||navMode()==="recipe")&&count()>0,why:"there's no list on the screen",
  run:a=>cmd({cmd:"open_result",index:Math.min(a.n,count())-1})},
 {id:"nav.next_step",label:"Go to the next recipe step",done:"Next step.",phrases:["next step"],keywords:["step","next"],available:()=>navMode()==="recipe",why:"no recipe is open",run:()=>cmd({cmd:"next_step"})},
 {id:"nav.prev_step",label:"Go to the previous recipe step",done:"Previous step.",phrases:["previous step"],keywords:["step","previous","back"],available:()=>navMode()==="recipe",why:"no recipe is open",run:()=>cmd({cmd:"prev_step"})},
 {id:"nav.close",label:"Close the navigator",done:"Closed.",phrases:["close the navigator","close the recipe","close the results","close the page","close the video"],
  keywords:["close","navigator","recipe","results","page"],available:()=>isOpen,why:"nothing is open",run:()=>cmd({cmd:"close"})},
 {id:"nav.back",label:"Go back in the navigator",done:"Back.",phrases:["go back to the results","back to the list"],keywords:["back","results","list"],available:()=>isOpen,why:"nothing is open",run:()=>cmd({cmd:"back"})},
 {id:"nav.scroll_down",label:"Scroll down",done:"Scrolling down.",phrases:["scroll down","scroll down a bit","page down"],keywords:["scroll","down","further","lower"],
  available:()=>isOpen,why:"there's nothing to scroll",run:()=>navScroll(1)},
 {id:"nav.scroll_up",label:"Scroll up",done:"Scrolling up.",phrases:["scroll up","scroll up a bit","page up"],keywords:["scroll","up","higher"],available:()=>isOpen,why:"there's nothing to scroll",run:()=>navScroll(-1)},
 {id:"nav.show_ingredients",label:"Show the ingredients",done:"Here are the ingredients.",phrases:["show the ingredients","show me the ingredients","go to the ingredients"],
  keywords:["ingredients","ingredient"],available:()=>navMode()==="recipe",why:"no recipe is open",
  run:()=>{const h=[...panel.querySelectorAll("h3")].find(x=>/^Ingredients/.test(x.textContent));if(h&&h.scrollIntoView)h.scrollIntoView({behavior:"smooth",block:"start"})}},
 {id:"nav.show_steps",label:"Show the steps",done:"Here are the steps.",phrases:["show the steps","show me the steps","go to the steps"],keywords:["steps","method","instructions"],
  available:()=>navMode()==="recipe",why:"no recipe is open",run:()=>{const h=panel.querySelector(".stepbar");if(h&&h.scrollIntoView)h.scrollIntoView({behavior:"smooth",block:"start"})}},
 {id:"nav.play_video",label:"Play video number n",done:"Playing it.",phrases:["play video {n}","play the {n} video","open the {n} video","play number {n}"],
  keywords:["video","clip","play","open"],args:()=>({n:{type:"int",min:1,max:Math.max(1,count())}}),available:()=>navMode()==="video"&&count()>0,why:"no videos are open",
  run:a=>cmd({cmd:"play_video",index:Math.min(a.n,count())-1})},
 {id:"nav.pause_video",label:"Pause the video",done:"Paused the video.",phrases:["pause the video"],keywords:["video","pause","stop"],available:()=>navMode()==="video",why:"no video is playing",run:()=>ytCmd("pauseVideo")},
 {id:"nav.resume_video",label:"Play the video",done:"Playing the video.",phrases:["play the video","resume the video"],keywords:["video","play","resume"],available:()=>navMode()==="video",why:"no video is open",run:()=>ytCmd("playVideo")},
]);
// The YouTube browser's own player (ytbrowse.py / the "#yt" widget above) -- separate from the navigator's video
// above. Only the zero-argument transport controls are registered here: picking what to play is free-text
// ("play X on YouTube"), which this phrase/keyword registry can't express -- that goes through intent.py instead.
UI.register("youtube",[
 {id:"youtube.pause",label:"Pause the YouTube video",done:"Paused.",phrases:["pause the youtube video","pause youtube"],keywords:["youtube","pause","stop"],
  available:()=>ytwPlaying,why:"nothing is playing",run:()=>ytwCmd("pauseVideo")},
 {id:"youtube.resume",label:"Play the YouTube video",done:"Playing.",phrases:["play the youtube video","resume the youtube video","resume youtube"],
  keywords:["youtube","play","resume"],available:()=>!!(ytwVideoId||ytwPlaylistId)&&!ytwPlaying,why:"nothing is loaded",run:()=>ytwCmd("playVideo")},
 {id:"youtube.next",label:"Play the next YouTube video",done:"Next.",phrases:["next youtube video","skip this youtube video"],keywords:["youtube","next","skip"],
  available:()=>!!ytwPlaylistId,why:"no playlist is playing",run:()=>ytwCmd("nextVideo")},
 {id:"youtube.previous",label:"Play the previous YouTube video",done:"Previous.",phrases:["previous youtube video","last youtube video"],keywords:["youtube","previous"],
  available:()=>!!ytwPlaylistId,why:"no playlist is playing",run:()=>ytwCmd("previousVideo")},
 {id:"youtube.stop",label:"Stop the YouTube player",done:"Stopped.",phrases:["stop the youtube video","stop the youtube player","stop youtube"],
  keywords:["youtube","stop"],available:()=>!!(ytwVideoId||ytwPlaylistId),why:"nothing is playing",run:()=>ytwStop()},
 {id:"youtube.expand",label:"Expand the YouTube player",done:"Here it is.",phrases:["expand the youtube player","show the youtube player","open the youtube player"],
  keywords:["youtube","expand","player","show"],available:()=>!!(ytwVideoId||ytwPlaylistId)&&!ytwPanelOpen,why:"nothing is playing",run:()=>ytwSetOpen(true)},
 {id:"youtube.collapse",label:"Close the YouTube player",done:"Closing it.",phrases:["close the youtube player","hide the youtube player","minimize the youtube player"],
  keywords:["youtube","close","player","hide"],available:()=>ytwPanelOpen,why:"the player isn't open",run:()=>ytwSetOpen(false)},
]);
UI.register("map",[
 {id:"map.show",label:"Show the family map",done:"Here's the map.",phrases:["show the map","show me the map","open the map","show the family map","map"],keywords:["map"],
  available:()=>canShowMap()&&!D.mapOpen,why:"something else is open on the screen",run:()=>D.showMap(true)},
 {id:"map.hide",label:"Close the map",done:"Closed the map.",phrases:["close the map","hide the map"],keywords:["map","close","hide"],
  available:()=>!!D.mapOpen,why:"the map isn't open",run:()=>D.showMap(false)},
 {id:"map.zoom_in",label:"Zoom in on the map",done:"Zooming in.",phrases:["zoom in","zoom in on the map","zoom into the map"],keywords:["map","zoom","closer"],available:mapShown,why:"the map isn't on the screen",run:()=>D.mapCtl("zoom_in")},
 {id:"map.zoom_out",label:"Zoom out on the map",done:"Zooming out.",phrases:["zoom out","zoom out on the map"],keywords:["map","zoom","farther","out"],available:mapShown,why:"the map isn't on the screen",run:()=>D.mapCtl("zoom_out")},
 {id:"map.home",label:"Center the map on home",done:"Centered on home.",phrases:["center the map on home","recenter the map","show home on the map","center on home"],
  keywords:["map","home","center","centre","recenter"],available:mapShown,why:"the map isn't on the screen",run:()=>D.mapCtl("home")},
 {id:"map.everyone",label:"Show everyone on the map",done:"Showing everyone.",phrases:["show everyone on the map","show everyone","where is everyone"],keywords:["map","everyone","everybody","family"],
  available:()=>mapShown()||canShowMap(),why:"the map isn't on the screen",run:()=>{if(!D.mapOpen)D.showMap(true);setTimeout(()=>D.mapCtl("everyone"),600)}},
]);
UI.register("weather",[
 {id:"weather.tomorrow",label:"Show tomorrow's weather",done:"Here's tomorrow.",phrases:["show tomorrows weather","show the weather for tomorrow","weather tomorrow"],
  keywords:["weather","tomorrow","forecast"],available:()=>chatShown()&&!!D.weatherReady,why:"the weather panel isn't visible",run:()=>D.weatherDetail(1)},
 {id:"weather.days",label:"Show the next days in detail",done:"Here's the forecast.",phrases:["show the forecast","show the next days","show the weather for the week","weather forecast"],
  keywords:["weather","forecast","days","week","rain"],available:()=>chatShown()&&!!D.weatherReady,why:"the weather panel isn't visible",run:()=>D.weatherDetail(0)},
 {id:"weather.close",label:"Close the forecast",done:"Closed the forecast.",phrases:["close the forecast","hide the forecast","close the weather"],keywords:["forecast","weather"],
  available:()=>D.weatherShown!=null,why:"the forecast isn't open",run:()=>D.weatherDetail(null)},
]);
UI.register("fox",[
 {id:"fox.nap",label:"Let the bear take a nap",done:"The bear is napping.",phrases:["bear go to sleep","let the bear sleep","bear take a nap","fox go to sleep","let the fox sleep","fox take a nap"],keywords:["bear","fox","nap","sleep"],
  available:()=>D.mode==="awake",why:"the screen is asleep",run:()=>D.foxCtl("nap")},
 {id:"fox.wake",label:"Wake the bear up",done:"The bear is awake.",phrases:["wake up bear","bear wake up","wake the bear","wake up fox","fox wake up","wake the fox"],keywords:["bear","fox","wake"],available:()=>true,run:()=>{D.wake&&D.wake();D.foxCtl("wake")}},
 {id:"fox.play",label:"Make the bear play",done:"The bear is playing.",phrases:["bear play","play with the bear","make the bear play","fox play","play with the fox","make the fox play"],keywords:["bear","fox","play"],available:()=>D.mode==="awake",why:"the screen is asleep",run:()=>D.foxCtl("play")},
 {id:"fox.excited",label:"Make the bear excited",done:"Hooray!",phrases:["bear get excited","make the bear happy","bear be happy","bear wave your arms","fox get excited","make the fox happy","fox be happy"],keywords:["bear","fox","excited","happy","wave"],available:()=>D.mode==="awake",why:"the screen is asleep",run:()=>D.foxCtl("excited")},
 {id:"fox.dance",label:"Make the bear dance",done:"Let's dance!",phrases:["make the bear dance","bear dance","dance bear","karu dance","dance karu","show me your moves","make the fox dance","fox dance"],keywords:["bear","fox","karu","dance","moves"],available:()=>D.mode==="awake",why:"the screen is asleep",run:()=>D.foxCtl("dance")},
]);
UI.register("app",[
 {id:"app.open",label:"Open the chat app",done:"Opening the chat.",phrases:["open the app","open the assistant app","show the app","open the assistant","open the chat app"],keywords:["app","assistant"],
  available:()=>!D.appOpen,why:"it's already open",run:()=>D.app(true)},
 {id:"app.close",label:"Go back to the home screen",done:"Back to the home screen.",phrases:["go back to the dashboard","back to the dashboard","show the dashboard","go home","home screen","show the home screen"],
  keywords:["dashboard","app","close"],available:()=>!!D.appOpen,why:"you're already on the dashboard",run:()=>D.app(false)},
 {id:"app.fullscreen_on",label:"Go fullscreen",done:"Going fullscreen.",phrases:["go fullscreen","go full screen","fullscreen on","full screen"],keywords:["fullscreen","full"],
  available:()=>!D.fullscreen,why:"it's already fullscreen",run:()=>D.setFullscreen(true)},
 {id:"app.fullscreen_off",label:"Leave fullscreen",done:"Leaving fullscreen.",phrases:["exit fullscreen","leave fullscreen","fullscreen off","exit full screen"],keywords:["fullscreen","full","exit","leave"],
  available:()=>!!D.fullscreen,why:"it isn't fullscreen",run:()=>D.setFullscreen(false)},
 {id:"app.mute",label:"Mute my voice",done:"Muting my voice.",confirm:true,phrases:withName(["mute your voice","mute flick","stop talking","be quiet flick","mute yourself"]),
  keywords:["mute","voice","talking","silent"],available:()=>!D.muted,why:"my voice is already muted",run:()=>D.mute(true)},
 {id:"app.unmute",label:"Unmute my voice",done:"My voice is back.",phrases:withName(["unmute your voice","unmute flick","unmute yourself","talk again","you can talk again"]),
  keywords:["unmute","voice","talk"],available:()=>!!D.muted,why:"my voice isn't muted",run:()=>D.mute(false)},
 {id:"app.sleep_screen",label:"Turn the screen off",done:"Good night.",phrases:["sleep the screen","turn the screen off","screen off","go to sleep screen","switch off the screen",
  "go to sleep","go sleep","just go to sleep","just go sleep","and go to sleep","and go sleep","and you can go to sleep","and you can go sleep"],
  keywords:["screen","sleep","off","dark"],available:()=>D.mode==="awake",why:"the screen is already asleep",run:()=>D.sleepScreen()},
]);
UI.register("chat",[
 {id:"chat.open",label:"Show the chat",done:"Here's the chat.",phrases:["open chat","open the chat","show the chat","show me the chat"],keywords:["chat","conversation","messages"],
  available:()=>!chatShown(),why:"the chat is already showing",run:()=>{if(D.appOpen)D.app(false);showFirst(()=>{})}},
 {id:"chat.scroll_up",label:"Scroll the chat up",done:"Scrolling up.",phrases:["scroll the chat up","scroll up in the chat"],keywords:["chat","scroll","up","messages","earlier"],
  available:chatShown,why:"the chat isn't showing",run:()=>chatScroll(-1)},
 {id:"chat.scroll_down",label:"Scroll the chat down",done:"Scrolling down.",phrases:["scroll the chat down","scroll down in the chat"],keywords:["chat","scroll","down","messages","latest"],
  available:chatShown,why:"the chat isn't showing",run:()=>chatScroll(1)},
]);
UI.register("library",libraryActions());
UI.register("automations",automationActions());
UI.register("calendar",calendarActions());
UI.register("lists",listsActions());
UI.register("menu",menuActions());
// opt-in: any element with data-voice="label" can be pressed by saying its label
const slug=t=>String(t||"").toLowerCase().replace(/[^a-z0-9]+/g,"_").replace(/^_|_$/g,"").slice(0,40);
function buttonActions(){return [...document.querySelectorAll("[data-voice]")].map(el=>{const lab=String(el.getAttribute("data-voice")||"").slice(0,40),l=lab.toLowerCase();
 return {id:"button."+slug(lab),widget:"button",label:"Press "+lab,done:"Done.",phrases:[l,"press "+l,"tap "+l,"click "+l,"push "+l],
  keywords:l.split(/\s+/).filter(w=>w.length>2),available:()=>el.offsetParent!==null&&!el.disabled,why:"that button isn't on the screen",run:()=>el.click()}}).filter(a=>a.id!=="button.")}

function context(){const M=Mus(),t=M.track,p=navP();   // code-built summary for the server; never lyrics text
 return {screen:D.mode==="awake"?"awake":"asleep",
  music:{playing:!!M.playing,title:t?t.title:null,artist:t?t.artist:null,expanded:kmShown()&&!!(KMk()&&KMk().playerOpen),lyrics_shown:kmShown()&&!!(KMk()&&KMk().lyricsOn),volume:M.volume??null},
  navigator:{mode:navMode(),title:navMode()==="recipe"||navMode()==="page"?(p.name||p.title||null):navMode()==="video"?((p.video||{}).title||null):navMode()==="results"?(p.query||null):null,
   step:navMode()==="recipe"?(cur.step||0)+1:null,total:navMode()==="recipe"?(p.steps||[]).length:null,count:count()||null},
  map:{shown:mapShown(),...(safe(()=>D.mapInfo(),null)||{})},weather:{detail:D.weatherShown!=null},
  library:{open:kmShown(),tab:null},automations_open:autoOpen,calendar_open:calOpen,
  app_open:!!D.appOpen,fullscreen:!!D.fullscreen,voice_muted:!!D.muted,fox:D.fox||null,chat_visible:chatShown()}}
function manifest(){const all=[...UI.actions.values(),...buttonActions()];
 return {actions:all.map(a=>{const av=!!safe(()=>a.available(),false);
  return {id:a.id,label:a.label,done:a.done||"",phrases:a.phrases||[],keywords:a.keywords||[],args:(typeof a.args==="function"?safe(a.args,{}):a.args)||{},confirm:!!a.confirm,available:av,
   why:av?"":String((typeof a.why==="function"?safe(()=>a.why(),""):a.why)||"")}}),context:context()}}
function stateSoon(){clearTimeout(sendT);sendT=setTimeout(sendState,400)}
async function sendState(force){const st=Q("#start");if(!tok()||(st&&!st.classList.contains("gone")))return;
 const m=manifest(),sig=JSON.stringify(m);if(!force&&sig===lastSig&&Date.now()-lastSent<30000)return;
 lastSig=sig;lastSent=Date.now();
 try{await fetch("/dash/ui-state",{method:"POST",headers:{"Content-Type":"application/json","X-Token":tok()},body:sig})}catch(e){}}
setInterval(()=>{const m=JSON.stringify(manifest());if(m!==lastSig)stateSoon()},1000);   // availability/context changed
setInterval(()=>sendState(true),30000);                                                 // heartbeat
window.uiManifest=manifest;

// keep the dashboard awake while the navigator or the player is open; open on reload if a state is active
setInterval(()=>{if((isOpen||plOpen)&&D.touch)D.touch()},5000);
poll();setInterval(()=>{if(!document.hidden)poll()},1500);

// ================= settings (⚙︎) + Karu's glow and shadow (look only; the sky itself is sky.js) =================
// Settings (localStorage): bgMode auto|static|off, fxMode full|light|off, panelStyle glass|solid -- sky.js reads
// the same body classes directly, so this module's job is just: apply them from storage, wire the ⚙︎ buttons,
// and keep his glow/shadow/light-pool lined up with wherever he actually is on screen.
const BD=(()=>{
 const gl=k=>{try{return localStorage[k]||""}catch(e){return""}},sl=(k,v)=>{try{localStorage[k]=v}catch(e){}};
 const OPT={bgMode:["weather","aurora","auto","static","off"],fxMode:["full","light","off"],panelStyle:["glass","solid"]};
 const opt=k=>OPT[k].includes(gl(k))?gl(k):OPT[k][0];
 // one-time switch to the new weather scenes , whatever background was saved before; afterwards the choice in ⚙︎ sticks
 if(gl("sceneIntro")!=="1"){sl("bgMode","weather");sl("sceneIntro","1")}
 function applyClasses(){const b=document.body;
  for(const m of OPT.bgMode)b.classList.toggle("bg-"+m,opt("bgMode")===m);
  for(const m of OPT.fxMode)b.classList.toggle("fx-"+m,opt("fxMode")===m);
  for(const m of OPT.panelStyle)b.classList.toggle("panels-"+m,opt("panelStyle")===m)}
 // ---- Karu's stage: glow follows his state, the shadow and light pool squash with the bounce
 const URLP={};location.search.slice(1).split("&").forEach(kv=>{const i=kv.indexOf("=");if(i>0)URLP[decodeURIComponent(kv.slice(0,i))]=decodeURIComponent(kv.slice(i+1))});
 const fp=Q("#foxpanel"),fg=Q("#foxground"),pool=Q("#foxpool"),fb=Q("#foxbox");
 let forcedFox=URLP.bgfox||"";
 function glowState(){if(forcedFox)return forcedFox;
  const f=D.fox;if(D.recording)return "listen";
  return f==="speaking"?"speak":f==="excited"?"excited":f==="playing"?"impatient":f==="dancing"?"dance":f==="asleep"||f==="napping"?"sleep":"idle"}
 function stage(bob){if(!fp)return;const g=glowState();if(fp.dataset.glow!==g)fp.dataset.glow=g;
  const el=fb&&fb.firstElementChild;if(!el||!fg)return;
  const r=el.getBoundingClientRect(),pr=fp.getBoundingClientRect();if(!r.width)return;
  // where the drawing really is inside its box (it keeps its aspect ratio): the built-in fox and Karu (karu.js) are 200x240, feet at y=234
  const nw=el.naturalWidth||200,nh=el.naturalHeight||240,k0=Math.min(r.width/nw,r.height/nh),dw=nw*k0,dh=nh*k0;
  const feet=el.tagName==="IMG"?r.top+(r.height+dh)/2-dh*.02:r.top+(r.height-dh)/2+234*k0;
  const w=dw*.62,h=Math.max(10,dw*.11),x=r.left-pr.left+r.width/2,y=feet-pr.top;
  const k=1+Math.max(-20,Math.min(5,bob||0))*.014;   // up in the air (bob < 0): smaller and fainter
  for(const [e,sc,op] of [[fg,1,.9],[pool,1.25,.85]]){e.style.width=w*sc+"px";e.style.height=h*sc+"px";e.style.left=(x-w*sc/2)+"px";e.style.top=(y-h*sc/2)+"px";
   e.style.transform=`scale(${k.toFixed(3)},${(k*.92+.08).toFixed(3)})`;e.style.opacity=String(Math.max(.25,op*k).toFixed(2))}}
 let pulse=0;
 document.addEventListener("foxframe",e=>{const d=e.detail||{};stage(d.bob);
  if(fp&&d.anim==="speak"&&opt("fxMode")!=="off")fp.style.setProperty("--pulse",(pulse^=1)?".55":".22")});   // the glow pulses with the mouth
 setInterval(()=>{const g=glowState();if(fp&&fp.dataset.glow!==g)fp.dataset.glow=g},500);
 // ---- settings controls (⚙︎)
 const HINT={full:"Full: a live, animated sky (sun, moon, clouds, stars, weather) and glass blur.",
  light:"Light: the same sky, redrawn about once a second instead of animated (for slower screens).",
  off:"Off: no sky effects, just a plain background."};   // (these describe Effects; the Aurora background ignores them except to pause its drift)
 function paint(){document.querySelectorAll(".seg[data-key]").forEach(g=>{const k=g.dataset.key,v=opt(k);
  g.querySelectorAll("button").forEach(b=>b.setAttribute("aria-checked",b.dataset.v===v?"true":"false"))});
  const h=Q("#lookhint");if(h)h.textContent=HINT[opt("fxMode")]}
 document.querySelectorAll(".seg[data-key]").forEach(g=>g.querySelectorAll("button").forEach(b=>b.addEventListener("click",()=>{
  sl(g.dataset.key,b.dataset.v);applyClasses();paint();if(window.Sky)window.Sky.update()})));
 const sc=Q("#setchip");if(sc)sc.addEventListener("click",paint);
 addEventListener("resize",()=>stage(0));
 applyClasses();paint();
 return {stage:()=>stage(0),opt};
})();
window.DASHBG=BD;
})();

// ---------------- "Karu today": what he did (did.py, GET /dash/did), newest first ----------------
// A mistake ("Sorry, ...", "I didn't catch what to do") in red; a tap shows what was heard and what he said, and for a
// list or the calendar, the button to fix it by hand. Every 30 s, and hidden while there's nothing yet today.
(function(){
 const panel=document.getElementById("didpanel"),box=document.getElementById("did");if(!panel||!box)return;
 let items=[],open=null;
 const esc=s=>String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
 const fix={list:["Open lists",()=>window.openLists&&window.openLists()],calendar:["Open calendar",()=>window.openCal&&window.openCal()],
            reminder:["Open calendar",()=>window.openCal&&window.openCal()]};
 function paint(){
  panel.hidden=!items.length;
  box.innerHTML=items.map((d,i)=>{const o=open===d.ts,f=fix[d.kind];
   return `<div class="di${d.failed?" bad":""}${o?" open":""}" data-i="${i}" role="button" tabindex="0"><span class="ic">${d.failed?"⚠️":esc(d.icon)}</span>`+
    `<span class="tx">${esc(d.said)}</span><span class="tm">${esc(d.time)}</span></div>`+
    (o?`<div class="dd"><b>Heard:</b> ${esc(d.heard)}<br><b>Karu:</b> ${esc(d.said)}${d.where==="phone"?" <i>(on the phone)</i>":""}`+
       (f?`<br><button data-fix="${i}">${f[0]}</button>`:"")+`</div>`:"")}).join("")}
 box.addEventListener("click",e=>{const b=e.target.closest("[data-fix]");if(b){const d=items[+b.dataset.fix];fix[d.kind][1]();return}
  const r=e.target.closest(".di");if(!r)return;const d=items[+r.dataset.i];open=open===d.ts?null:d.ts;paint()});
 async function load(){
  try{const t=typeof tok==="function"?tok():"",r=await fetch("/dash/did",{headers:{"X-Token":t||""}});if(!r.ok)return;
   items=(await r.json()).items||[];if(open&&!items.some(d=>d.ts===open))open=null;paint()}catch(e){}}
 load();setInterval(()=>{if(!document.hidden)load()},30000);
})();
