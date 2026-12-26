// The app's YouTube tab: search videos/playlists, play them on the dashboard's YouTube player (a
// youtube-nocookie.com iframe there, not here), and set a video/playlist as the welcome-home or morning song.
// All remote text via textContent; thumbnails are hotlinked from i.ytimg.com (no auth needed).
(()=>{
const Q=s=>document.querySelector(s);
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
function el(tag,props,...kids){const e=document.createElement(tag);
 for(const[k,v]of Object.entries(props||{})){if(v==null||v===false)continue;
  if(k==="text")e.textContent=String(v);else if(k==="class")e.className=v;else if(k==="on")e.onclick=v;else e.setAttribute(k,v)}
 for(const k of kids)if(k!=null&&k!==false)e.appendChild(typeof k==="string"?document.createTextNode(k):k);
 return e}
const safeUrl=u=>typeof u==="string"&&/^https?:\/\//i.test(u)?u:null;
function img(src,cls){const u=safeUrl(src);if(!u)return null;
 const i=el("img",{class:cls,alt:"",loading:"lazy",referrerpolicy:"no-referrer",decoding:"async"});i.referrerPolicy="no-referrer";
 i.onerror=()=>i.remove();i.src=u;return i}

document.head.insertAdjacentHTML("beforeend",`<style>
#ytwrap{display:flex;flex-direction:column;gap:12px}
#ytchoices{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 14px;font-size:14px;display:flex;flex-wrap:wrap;gap:16px}
#ytchoices b{color:var(--acc)}
#ytnow{display:none;align-items:center;gap:12px;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:10px;flex-wrap:wrap}
#ytnow.on{display:flex}
#ytnow .cv{width:56px;height:56px;border-radius:10px;object-fit:cover;background:var(--chip);display:grid;place-items:center;flex:none;font-size:22px}
#ytnow .tt{flex:1;min-width:160px}#ytnow .tt b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#ytnow .tt small{color:var(--mut)}
#ytsearchrow{display:flex;gap:8px;flex-wrap:wrap}
#ytsearchrow input{flex:1;min-width:180px;padding:10px 12px;border-radius:10px}
.ytseg{display:flex;gap:6px}.ytseg button{background:var(--chip);color:var(--tx);border:0;border-radius:999px;padding:8px 16px;cursor:pointer;font:inherit}
.ytseg button.on{background:var(--acc);color:var(--acc2);font-weight:700}
#ytpaste{display:flex;gap:8px;flex-wrap:wrap}#ytpaste input{flex:1;min-width:180px;padding:10px 12px;border-radius:10px}
#ytresults{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}
.ytcard{background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden;display:flex;flex-direction:column}
.ytimg{width:100%;aspect-ratio:16/9;object-fit:cover;background:var(--chip);display:block}
.ytimg.ph{display:grid;place-items:center;font-size:32px}
.yttext{padding:10px 12px}.yttitle{font-weight:700;font-size:15px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ytmeta{color:var(--mut);font-size:13px;margin-top:3px}
.ytbtns{display:flex;flex-wrap:wrap;gap:6px;padding:0 12px 12px}
.ytb{background:var(--chip);color:var(--tx);border:0;border-radius:999px;padding:7px 12px;font-size:13px;cursor:pointer}
.ytb.big{background:var(--acc);color:var(--acc2);font-weight:700}
.ythint{color:var(--mut);font-size:14px}
</style>`);

let kind="video",results=[],busy=false,choices={};

async function api(path,opts){
 try{const r=await fetch(path,Object.assign({headers:{"Content-Type":"application/json","X-Token":tok()}},opts||{}));
  const j=await r.json().catch(()=>({}));return{ok:r.ok,status:r.status,body:j}}
 catch(e){return{ok:false,status:0,body:{detail:"Can't reach the server"}}}}

function thumb(r){return img(r.thumbnail,"ytimg")||el("div",{class:"ytimg ph"},r.kind==="playlist"?"📑":"▶")}
function metaLine(r){return [r.channel,r.duration||(r.item_count?r.item_count+" videos":"")].filter(Boolean).join(" · ")}

function actionButtons(item,kindOfItem){
 const vid=kindOfItem==="playlist"?null:item.id,pid=kindOfItem==="playlist"?item.id:null;
 const setFor=(key,label)=>el("button",{class:"ytb",on:()=>setChoice(key,vid,pid,item.title)},label);
 const clearFrom=Object.entries(choices).filter(([k,c])=>c&&((vid&&c.video_id===vid)||(pid&&c.playlist_id===pid))).map(([k])=>k);
 const btns=[el("button",{class:"ytb big",on:()=>playNow(vid,pid)},"▶ Play now"),
  setFor("welcome_home","🏠 Set as welcome-home"),setFor("morning_greeting","🌅 Set as morning")];
 if(clearFrom.length)btns.push(el("button",{class:"ytb",on:()=>clearChoice(clearFrom[0])},"✕ Clear"));
 return btns}

async function playNow(vid,pid){
 const r=await api("/dash/push",{method:"POST",body:JSON.stringify({type:"youtube",payload:{cmd:"play",video_id:vid,playlist_id:pid}})});
 if(!r.ok)msg(r.body.detail||"Couldn't start it")}
async function setChoice(key,vid,pid,title){
 const r=await api(`/youtube/media/${key}`,{method:"POST",body:JSON.stringify({video_id:vid,playlist_id:pid,title})});
 if(r.ok){await loadChoices();renderResults()}else msg(r.body.detail||"Couldn't save that")}
async function clearChoice(key){
 await api(`/youtube/media/${key}`,{method:"DELETE"});await loadChoices();renderResults()}
async function preview(key){
 const r=await api(`/youtube/media/${key}/preview`,{method:"POST"});
 if(!r.ok)msg(r.body.detail||"Nothing saved to preview")}
async function loadChoices(){
 const r=await api("/youtube/media");if(r.ok)choices=r.body;paintChoices()}
function paintChoices(){
 const box=Q("#ytchoices");if(!box)return;box.textContent="";
 for(const[key,label]of[["welcome_home","Welcome home"],["morning_greeting","Morning"]]){
  const c=choices[key];
  box.append(el("span",{},`${label}: `,el("b",{text:c?(c.title||c.video_id||c.playlist_id):"not set"}),
   c?el("button",{class:"ytb",style:"margin-left:6px",on:()=>preview(key)},"▶ Preview"):null,
   c?el("button",{class:"ytb",style:"margin-left:4px",on:()=>clearChoice(key)},"✕"):null))}}

let nowTimer=0;
async function pollNow(){
 if(!Q("#ytnow")){clearInterval(nowTimer);return}   // the tab was switched away from: stop polling
 if(document.hidden)return;
 const r=await api("/dash/state");
 if(r.ok)paintNow(r.body.youtube||null)}
function paintNow(yt){
 const box=Q("#ytnow");if(!box)return;
 const playing=!!(yt&&yt.playing&&(yt.video_id||yt.playlist_id));
 box.classList.toggle("on",playing);
 if(!playing)return;
 box.querySelector(".tt b").textContent=yt.title||yt.video_id||yt.playlist_id;
 box.querySelector(".tt small").textContent=yt.playlist_id?"Playing a playlist on the dashboard":"Playing on the dashboard";
 const btns=box.querySelector(".ytbtns");btns.textContent="";
 btns.append(...actionButtons({id:yt.video_id||yt.playlist_id,title:yt.title},yt.playlist_id?"playlist":"video").slice(1))}   // skip "Play now": it already is

let msgT=0;
function msg(t){const m=Q("#ytmsg");if(!m)return;m.textContent=t||"";clearTimeout(msgT);if(t)msgT=setTimeout(()=>m.textContent="",5000)}

function renderResults(){
 const box=Q("#ytresults");if(!box)return;box.textContent="";
 if(!results.length){box.append(el("p",{class:"ythint",text:busy?"Searching…":"No results yet. Search above, or paste a link."}));return}
 for(const r of results){
  box.append(el("div",{class:"ytcard"},thumb(r),el("div",{class:"yttext"},el("div",{class:"yttitle",text:r.title}),
   el("div",{class:"ytmeta",text:metaLine(r)})),el("div",{class:"ytbtns"},...actionButtons(r,kind))))}}

async function search(q){
 if(!q){results=[];renderResults();return}
 busy=true;renderResults();
 const r=await api(`/youtube/search?q=${encodeURIComponent(q)}&kind=${kind}&n=15`);
 busy=false;
 if(r.ok){results=(r.body.results||[]).map(x=>Object.assign({kind},x))}
 else{results=[];msg(r.body.detail||"Search failed")}
 renderResults()}

async function pasteLink(url){
 if(!url)return;
 const r=await api(`/youtube/resolve?url=${encodeURIComponent(url)}`);
 if(!r.ok){msg(r.body.detail||"Couldn't resolve that link");return}
 results=[r.body];kind=r.body.kind;paintSeg();renderResults()}

function paintSeg(){document.querySelectorAll(".ytseg button").forEach(b=>b.classList.toggle("on",b.dataset.k===kind))}

window.youtubeMount=function(){
 const c=Q("#composer");Q("#list").textContent="";c.textContent="";
 const q=el("input",{type:"search",placeholder:"Search YouTube videos or playlists",autocomplete:"off"});
 let t=0;q.oninput=()=>{clearTimeout(t);t=setTimeout(()=>search(q.value.trim()),400)};
 const vbtn=el("button",{"data-k":"video",class:"on",on:()=>{kind="video";paintSeg();search(q.value.trim())},text:"Videos"});
 const pbtn=el("button",{"data-k":"playlist",on:()=>{kind="playlist";paintSeg();search(q.value.trim())},text:"Playlists"});
 const link=el("input",{type:"url",placeholder:"Paste a YouTube link (video or playlist)",autocomplete:"off"});
 link.onkeydown=e=>{if(e.key==="Enter"){pasteLink(link.value.trim());link.value=""}};
 const pastebtn=el("button",{class:"ytb big",on:()=>{pasteLink(link.value.trim());link.value=""}},"Open");
 c.append(el("div",{id:"ytwrap"},
  el("div",{id:"ytchoices"}),
  el("div",{id:"ytnow"},el("div",{class:"cv",text:"📺"}),el("div",{class:"tt"},el("b",{}),el("small",{})),el("div",{class:"ytbtns"})),
  el("div",{id:"ytsearchrow"},q,el("div",{class:"ytseg"},vbtn,pbtn)),
  el("div",{id:"ytpaste"},link,pastebtn),
  el("div",{id:"ytmsg",class:"ythint"}),
  el("div",{id:"ytresults"})));
 loadChoices();renderResults();
 clearInterval(nowTimer);pollNow();nowTimer=setInterval(pollNow,3000)};
})();
