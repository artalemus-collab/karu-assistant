// Music library browser and playlists, shared by the dashboard (dashx.js) and the app's Music tab (music.js).
// window.Library(root, {onClose}) -> {show(tab), clear(), tab, shown}. Browsing reads /music/library/*, playing goes to
// /music/cmd (the dashboard plays whatever the server's player state says), playlists go to /music/playlists.
// All remote text goes in through textContent; only our own signed cover URLs are used.
(()=>{
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
function el(tag,props,...kids){const e=document.createElement(tag);
 for(const[k,v]of Object.entries(props||{})){if(v==null||v===false)continue;
  if(k==="text")e.textContent=String(v);else if(k==="class")e.className=v;else if(k==="on")e.onclick=v;else e.setAttribute(k,v)}
 for(const k of kids)if(k!=null&&k!==false)e.appendChild(typeof k==="string"?document.createTextNode(k):k);
 return e}
document.head.insertAdjacentHTML("beforeend",`<style>
.libview{display:flex;flex-direction:column;min-height:0;height:100%;position:relative}
.libview .navbar{display:flex;align-items:center;gap:10px;padding:12px;border-bottom:1px solid var(--line)}
.libview .nb{background:var(--chip);color:var(--tx);border:0;border-radius:999px;min-height:52px;padding:0 20px;font:inherit;font-size:17px;cursor:pointer;flex:none}
.libview .nb.big{background:var(--acc);color:var(--acc2);font-weight:700}
.libview .navbody{flex:1;min-height:0;overflow-y:auto;padding:14px}
.libview .rmeta{font-size:16px;margin:4px 0}
.libview h2{margin:0 0 6px;font-size:24px}.libview h3{font-size:19px;margin:16px 0 8px}
.ltabs{display:flex;gap:8px;flex-wrap:wrap;flex:1}.ltab{background:none;border:2px solid var(--line);color:var(--tx);border-radius:999px;min-height:52px;padding:0 20px;font:inherit;font-size:18px;cursor:pointer}
.ltab.on{background:var(--acc);border-color:var(--acc);color:var(--acc2);font-weight:700}
.lchips{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 14px}.lchip{background:var(--chip);color:var(--tx);border:0;border-radius:999px;min-height:46px;min-width:46px;padding:0 14px;font:inherit;font-size:17px;cursor:pointer}
.lchip.on{background:var(--acc);color:var(--acc2)}
.lgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:14px}
.lcard{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:0;overflow:hidden;color:var(--tx);cursor:pointer;font:inherit;text-align:left}
.lcard img,.lcard .ph{width:100%;aspect-ratio:1;object-fit:cover;display:block;background:var(--chip)}.lcard .ph{display:grid;place-items:center;font-size:44px}
.lcard b{display:block;padding:8px 10px 0;font-size:16px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.lcard small{display:block;padding:0 10px 10px;color:var(--mut);font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lrow{display:flex;align-items:center;gap:12px;width:100%;min-height:62px;padding:6px 10px;border:0;border-bottom:1px solid var(--line);background:none;color:var(--tx);font:inherit;text-align:left;cursor:pointer}
.lrow img,.lrow .ph{width:48px;height:48px;border-radius:8px;object-fit:cover;flex:none;background:var(--chip)}.lrow .ph{display:grid;place-items:center}
.lrow .lt{flex:1;min-width:0}.lrow .lt b{display:block;font-size:17px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.lrow .lt small{color:var(--mut);font-size:14px}
.lrow .lx{background:var(--chip);border:0;color:var(--tx);border-radius:999px;width:48px;height:48px;font-size:18px;cursor:pointer;flex:none}
.lhead{display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-bottom:14px}.lhead img{width:140px;height:140px;border-radius:14px;object-fit:cover}
.lhead h2{margin:0 0 6px}.lacts{display:flex;gap:8px;flex-wrap:wrap}
.lsearch{width:100%;font-size:20px;padding:14px;border-radius:14px;margin-bottom:12px}
.lsheet{position:absolute;left:0;right:0;bottom:0;max-height:75%;overflow-y:auto;background:var(--panel,var(--card));border-top:2px solid var(--acc);border-radius:20px 20px 0 0;padding:16px;z-index:5;box-shadow:0 -20px 50px #000a}
.lsheet h3{margin:0 0 12px!important}.lsheet .nb{width:100%;margin:0 0 8px;justify-content:flex-start;text-align:left}
.lstat{padding:0 18px;color:var(--acc);font-size:16px;min-height:1.4em}
.lmore{display:block;margin:16px auto}
</style>`);
window.Library=function(root,opts){opts=opts||{};root.classList.add("libview");const lib=root;
let shown=false,libTab=opts.tab||"artists",libStack=[],libArtists=null,libArtT=0,albSort="alphabeticalByName",albGenre="",libLetter=null,libQ="",statT=0;
// Same area as the navigator. Browsing reads /music/library/*, playing goes to /music/cmd (the dashboard's player
// follows the server state as usual), playlists go to /music/playlists. All remote text via textContent.



async function lapi(path,opt){opt=opt||{};const r=await fetch(path,{...opt,headers:{"Content-Type":"application/json","X-Token":tok()}});
 const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||("error "+r.status));return j}
function lstat(t){const e=lib.querySelector(".lstat");if(!e)return;e.textContent=t||"";clearTimeout(statT);if(t)statT=setTimeout(()=>{e.textContent=""},6000)}
async function musicCmd(b){try{const j=await lapi("/music/cmd",{method:"POST",body:JSON.stringify(b)});lstat(String(j.say||"").split(" The dashboard")[0])}catch(e){lstat(e.message)}}
const dur=s=>{s=Math.round(s||0);return s>=3600?Math.floor(s/3600)+" h "+Math.floor(s%3600/60)+" min":Math.floor(s/60)+":"+String(s%60).padStart(2,"0")};
const limg=(u,cls)=>{if(typeof u!=="string"||!/^\/music\/media\/cover\//.test(u))return null;const i=el("img",{alt:"",loading:"lazy",class:cls||""});i.src=u;i.onerror=()=>i.replaceWith(el("div",{class:"ph",text:"♪"}));return i};


function libGo(view){libStack.push(view);libRender()}
function libBack(){libStack.pop();libRender()}

function libRender(){if(!shown)return;lib.textContent="";
 const tabs=el("div",{class:"ltabs"},...[["artists","Artists"],["albums","Albums"],["songs","Songs"],["playlists","Playlists"]].map(([k,l])=>
  el("button",{class:"ltab"+(libTab===k&&!libStack.length?" on":""),on:()=>{libTab=k;libStack=[];libRender()},text:l})));
 lib.append(el("div",{class:"navbar"},libStack.length?el("button",{class:"nb",on:libBack,text:"← Back"}):null,tabs,
  opts.onClose?el("button",{class:"nb",on:opts.onClose,"aria-label":"Close the library",text:"✕"}):null));
 const body=el("div",{class:"navbody"});lib.append(body,el("div",{class:"lstat"}));
 const v=libStack[libStack.length-1];
 const fn=v?{artist:vArtist,album:vAlbum,playlist:vPlaylist}[v.type]:{artists:vArtists,albums:vAlbums,songs:vSongs,playlists:vPlaylists}[libTab];
 fn(body,v).catch(e=>{body.append(el("p",{text:"Couldn't load this: "+e.message}))})}

async function vArtists(b){if(!libArtists||Date.now()-libArtT>600000){libArtists=(await lapi("/music/library/artists")).groups;libArtT=Date.now()}
 if(!libLetter||!libArtists.some(g=>g.letter===libLetter))libLetter=(libArtists[0]||{}).letter;
 b.append(el("div",{class:"lchips"},...libArtists.map(g=>el("button",{class:"lchip"+(g.letter===libLetter?" on":""),on:()=>{libLetter=g.letter;libRender()},text:g.letter}))));
 const g=libArtists.find(x=>x.letter===libLetter)||{artists:[]};
 b.append(...g.artists.map(a=>el("button",{class:"lrow",on:()=>libGo({type:"artist",id:a.id})},limg(a.coverUrl)||el("div",{class:"ph",text:"🎤"}),
  el("div",{class:"lt"},el("b",{text:a.name}),el("small",{text:`${a.albumCount} album${a.albumCount===1?"":"s"} · ${a.songCount} songs`})))))}

async function vArtist(b,v){const a=await lapi("/music/library/artist/"+encodeURIComponent(v.id));
 b.append(el("div",{class:"lhead"},limg(a.coverUrl),el("div",{},el("h2",{text:a.name}),el("div",{class:"lacts"},
  el("button",{class:"nb big",on:()=>musicCmd({cmd:"play_artist",id:a.id}),text:"▶ Play"}),el("button",{class:"nb",on:()=>musicCmd({cmd:"play_artist",id:a.id,shuffle:true}),text:"🔀 Shuffle"}),
  el("button",{class:"nb",on:()=>sheet({kind:"artist",id:a.id,name:a.name}),text:"⋯ More"})))));
 b.append(albumGrid(a.albums))}

function albumGrid(albums,into){const g=into||el("div",{class:"lgrid"});
 albums.forEach(a=>g.append(el("button",{class:"lcard",on:()=>libGo({type:"album",id:a.id})},limg(a.coverUrl)||el("div",{class:"ph",text:"💿"}),
  el("b",{text:a.name}),el("small",{text:[a.artist,a.year].filter(Boolean).join(" · ")}))));return g}

async function vAlbums(b){const sorts=[["alphabeticalByName","A–Z"],["newest","Newest"],["recent","Recently played"],["frequent","Most played"],["random","Random"],["byGenre","Genre…"]];
 b.append(el("div",{class:"lchips"},...sorts.map(([k,l])=>el("button",{class:"lchip"+(albSort===k?" on":""),on:()=>{albSort=k;if(k!=="byGenre")albGenre="";libRender()},
  text:k==="byGenre"&&albGenre?"Genre: "+albGenre:l}))));
 if(albSort==="byGenre"&&!albGenre){const gs=(await lapi("/music/library/genres")).genres;
  b.append(el("div",{class:"lchips"},...gs.slice(0,60).map(g=>el("button",{class:"lchip",on:()=>{albGenre=g.name;libRender()},text:`${g.name} (${g.albumCount})`}))));return}
 const grid=el("div",{class:"lgrid"});b.append(grid);let off=0;
 const more=el("button",{class:"nb lmore",text:"Load more"});
 async function load(){more.disabled=true;
  const j=await lapi(`/music/library/albums?type=${encodeURIComponent(albSort)}&size=60&offset=${off}`+(albGenre?"&genre="+encodeURIComponent(albGenre):""));
  albumGrid(j.albums,grid);off+=j.albums.length;more.disabled=false;more.hidden=!j.more;if(!j.albums.length&&!off)grid.append(el("p",{text:"No albums."}))}
 more.onclick=load;b.append(more);
 b.addEventListener("scroll",()=>{if(!more.hidden&&!more.disabled&&b.scrollTop+b.clientHeight>b.scrollHeight-400)load()},{passive:true});
 await load()}

async function vAlbum(b,v){const a=await lapi("/music/library/album/"+encodeURIComponent(v.id));
 b.append(el("div",{class:"lhead"},limg(a.coverUrl),el("div",{},el("h2",{text:a.name}),
  el("div",{class:"rmeta",text:[a.artist,a.year,`${a.songCount} songs`,dur(a.duration)].filter(Boolean).join(" · ")}),
  el("div",{class:"lacts"},el("button",{class:"nb big",on:()=>musicCmd({cmd:"play_album",id:a.id}),text:"▶ Play"}),
   el("button",{class:"nb",on:()=>musicCmd({cmd:"play_album",id:a.id,shuffle:true}),text:"🔀 Shuffle"}),
   el("button",{class:"nb",on:()=>sheet({kind:"album",id:a.id,name:a.name}),text:"⋯ More"})))));
 b.append(...a.tracks.map(t=>songRow(t)))}

function songRow(t,extra){return el("button",{class:"lrow",on:()=>sheet({kind:"song",id:t.id,name:t.name})},limg(t.coverUrl)||el("div",{class:"ph",text:"♪"}),
 el("div",{class:"lt"},el("b",{text:(t.track?t.track+". ":"")+t.name}),el("small",{text:[t.artist,t.album,dur(t.duration)].filter(Boolean).join(" · ")})),extra||null)}

async function vSongs(b){const box=el("input",{class:"lsearch",type:"search",placeholder:"Search songs, artists, albums…","aria-label":"Search songs"});box.value=libQ;
 const list=el("div"),more=el("button",{class:"nb lmore",text:"Load more",hidden:""});b.append(box,list,more);let off=0,t=0;
 async function load(reset){if(reset){off=0;list.textContent=""}const q=box.value.trim();libQ=q;if(!q){more.hidden=true;return}
  more.disabled=true;const j=await lapi(`/music/library/songs?q=${encodeURIComponent(q)}&size=50&offset=${off}`);if(box.value.trim()!==q)return;
  j.songs.forEach(s=>list.append(songRow(s)));off+=j.songs.length;more.hidden=!j.more;more.disabled=false;
  if(!off)list.append(el("p",{text:"No songs found."}))}
 box.oninput=()=>{clearTimeout(t);t=setTimeout(()=>load(true).catch(e=>lstat(e.message)),350)};more.onclick=()=>load(false).catch(e=>lstat(e.message));
 if(libQ)await load(true);setTimeout(()=>box.focus(),50)}

async function vPlaylists(b){const ps=(await lapi("/music/playlists")).playlists;
 b.append(el("div",{class:"lacts",style:"margin-bottom:12px"},el("button",{class:"nb big",on:()=>newPlaylistSheet(null),text:"＋ New playlist"})));
 if(!ps.length)b.append(el("p",{text:"No playlists yet."}));
 b.append(...ps.map(p=>el("button",{class:"lrow",on:()=>libGo({type:"playlist",id:p.id})},limg(p.coverUrl)||el("div",{class:"ph",text:"📃"}),
  el("div",{class:"lt"},el("b",{text:p.name}),el("small",{text:`${p.songCount} songs · ${dur(p.duration)}`+(p.editable?"":" · by "+(p.owner||"someone else"))})))))}

async function vPlaylist(b,v){const p=await lapi("/music/playlists/"+encodeURIComponent(v.id));
 const acts=el("div",{class:"lacts"},el("button",{class:"nb big",on:()=>musicCmd({cmd:"play_playlist",id:p.id}),text:"▶ Play"}),
  el("button",{class:"nb",on:()=>musicCmd({cmd:"play_playlist",id:p.id,shuffle:true}),text:"🔀 Shuffle"}),
  el("button",{class:"nb",on:()=>sheet({kind:"playlist",id:p.id,name:p.name}),text:"⋯ More"}));
 if(p.editable){acts.append(el("button",{class:"nb",on:()=>renameSheet(p),text:"✎ Rename"}),el("button",{class:"nb",on:()=>deleteSheet(p),text:"🗑 Delete"}))}
 b.append(el("div",{class:"lhead"},limg(p.coverUrl),el("div",{},el("h2",{text:p.name}),el("div",{class:"rmeta",text:`${p.songCount} songs · ${dur(p.duration)}`}),acts)));
 p.tracks.forEach((t,i)=>b.append(songRow(t,p.editable?el("button",{class:"lx","aria-label":"Remove from playlist",text:"✕",
  on:async e=>{e.stopPropagation();try{await lapi("/music/playlists/"+encodeURIComponent(p.id),{method:"PATCH",body:JSON.stringify({remove_indexes:[i]})});lstat("Removed "+t.name+".");libRender()}catch(x){lstat(x.message)}}}):null)))}

// ---- action sheets (inside the panel; no browser dialogs) ----
function closeSheet(){const s=lib.querySelector(".lsheet");if(s)s.remove()}
function openSheet(title,...kids){closeSheet();const s=el("div",{class:"lsheet"},el("h3",{text:title}),...kids,el("button",{class:"nb",on:closeSheet,text:"Cancel"}));lib.append(s);return s}
function sheet(it){const b=(t,f)=>el("button",{class:"nb",on:()=>{closeSheet();f()},text:t});
 const playCmd={song:"play_song",album:"play_album",artist:"play_artist",playlist:"play_playlist"}[it.kind];
 const addKey={song:"songId",album:"albumId",playlist:"playlistId"}[it.kind];
 openSheet(it.name,b("▶ Play",()=>musicCmd({cmd:playCmd,id:it.id})),it.kind!=="song"?b("🔀 Shuffle",()=>musicCmd({cmd:playCmd,id:it.id,shuffle:true})):null,
  it.kind==="song"?b("⏭ Play next",()=>musicCmd({cmd:"queue_next",songId:it.id})):null,
  addKey?b("➕ Add to queue",()=>musicCmd({cmd:"queue_add",[addKey]:it.id})):null,
  b("📃 Add to playlist…",()=>addToPlaylistSheet(it)),b("✨ New playlist from this",()=>newPlaylistSheet(it)))}
async function songIdsOf(it){   // album/artist/playlist -> song ids (max 500)
 if(it.kind==="song")return [it.id];
 if(it.kind==="album")return (await lapi("/music/library/album/"+encodeURIComponent(it.id))).tracks.map(t=>t.id);
 if(it.kind==="playlist")return (await lapi("/music/playlists/"+encodeURIComponent(it.id))).tracks.map(t=>t.id);
 const a=await lapi("/music/library/artist/"+encodeURIComponent(it.id));let ids=[];
 for(const al of a.albums){if(ids.length>=500)break;ids=ids.concat((await lapi("/music/library/album/"+encodeURIComponent(al.id))).tracks.map(t=>t.id))}
 return ids.slice(0,500)}
async function addToPlaylistSheet(it){const ps=(await lapi("/music/playlists")).playlists.filter(p=>p.editable&&!(it.kind==="playlist"&&p.id===it.id));
 openSheet("Add “"+it.name+"” to…",...ps.map(p=>el("button",{class:"nb",text:`${p.name} (${p.songCount})`,on:async()=>{closeSheet();
  try{const ids=await songIdsOf(it),room=500-p.songCount;if(room<=0)throw new Error(p.name+" is full (500 songs)");
   await lapi("/music/playlists/"+encodeURIComponent(p.id),{method:"PATCH",body:JSON.stringify({add:ids.slice(0,room)})});
   lstat(`Added ${Math.min(ids.length,room)} song${ids.length===1?"":"s"} to ${p.name}.`);if(libStack.length&&libStack[libStack.length-1].type==="playlist")libRender()}catch(e){lstat(e.message)}}})),
  el("button",{class:"nb",on:()=>newPlaylistSheet(it),text:"＋ New playlist…"}))}
function nameForm(label,value,go){const inp=el("input",{class:"lsearch",maxlength:"60","aria-label":label,placeholder:label});inp.value=value||"";
 const ok=el("button",{class:"nb big",text:"Save",on:async()=>{ok.disabled=true;try{await go(inp.value)}catch(e){lstat(e.message);ok.disabled=false}}});
 inp.onkeydown=e=>{if(e.key==="Enter")ok.click()};setTimeout(()=>inp.focus(),50);return [inp,ok]}
function newPlaylistSheet(it){openSheet(it?"New playlist from “"+it.name+"”":"New playlist",...nameForm("Playlist name",it?it.name:"",async name=>{
 const ids=it?await songIdsOf(it):[];const p=await lapi("/music/playlists",{method:"POST",body:JSON.stringify({name,songIds:ids})});
 closeSheet();lstat(`Created ${p.name} with ${p.songCount} songs.`);libTab="playlists";libStack=[{type:"playlist",id:p.id}];libRender()}))}
function renameSheet(p){openSheet("Rename “"+p.name+"”",...nameForm("New name",p.name,async name=>{
 await lapi("/music/playlists/"+encodeURIComponent(p.id),{method:"PATCH",body:JSON.stringify({rename:name})});closeSheet();lstat("Renamed.");libRender()}))}
function deleteSheet(p){openSheet("Delete “"+p.name+"”? This can't be undone.",el("button",{class:"nb big",text:"Yes, delete it",on:async()=>{
 try{await lapi("/music/playlists/"+encodeURIComponent(p.id),{method:"DELETE"});closeSheet();lstat("Deleted "+p.name+".");libBack()}catch(e){lstat(e.message)}}}))}
return {show(tab){shown=true;if(tab){libTab=tab;libStack=[]}libRender()},clear(){shown=false;libStack=[];root.textContent=""},
 get tab(){return libTab},get shown(){return shown},render:libRender}};
})();
