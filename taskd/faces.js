// The app's Faces tab: local face recognition settings (on/off, threshold), enrolled people (with delete),
// enroll a new person from this browser's own camera or from photo files, and a "test" page to try a photo
// or the camera and see who it recognizes and the score, for tuning the threshold.
// Nothing here ever uploads a face photo anywhere but this server's own /faces/... endpoints.
(()=>{
const Q=s=>document.querySelector(s);
const tok=()=>{try{return localStorage.tok||""}catch(e){return""}};
function el(tag,props,...kids){const e=document.createElement(tag);
 for(const[k,v]of Object.entries(props||{})){if(v==null||v===false)continue;
  if(k==="text")e.textContent=String(v);else if(k==="class")e.className=v;else if(k==="on")e.onclick=v;else e.setAttribute(k,v)}
 for(const k of kids)if(k!=null&&k!==false)e.appendChild(typeof k==="string"?document.createTextNode(k):k);
 return e}

document.head.insertAdjacentHTML("beforeend",`<style>
#fcwrap{display:flex;flex-direction:column;gap:14px}
.fccard{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px}
.fcrow{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.fcswitch{appearance:none;width:44px;height:26px;border-radius:999px;background:var(--chip);position:relative;cursor:pointer;flex:none}
.fcswitch:checked{background:var(--acc)}
.fcswitch::after{content:"";position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#fff;transition:left .15s}
.fcswitch:checked::after{left:21px}
.fcb{background:var(--chip);color:var(--tx);border:0;border-radius:999px;padding:8px 14px;font-size:13px;cursor:pointer}
.fcb.big{background:var(--acc);color:var(--acc2);font-weight:700}
.fcb.bad{background:var(--bad,#c0392b);color:#fff}
.fcperson{display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--line)}
.fcperson:last-child{border-bottom:0}
.fcperson b{flex:1}
.fchint{color:var(--mut);font-size:13px}
#fcvideo,#fcvideo2{width:100%;max-width:360px;border-radius:12px;background:#000;display:block}
#fcenrollstatus,#fctestresult{margin-top:8px;font-size:14px}
.fcscore{font-variant-numeric:tabular-nums}
</style>`);

async function api(path,opts){
 try{const r=await fetch(path,Object.assign({headers:{"Content-Type":"application/json","X-Token":tok()}},opts||{}));
  const j=await r.json().catch(()=>({}));return{ok:r.ok,status:r.status,body:j}}
 catch(e){return{ok:false,status:0,body:{detail:"Can't reach the server"}}}}

function shot(video){
 const c=document.createElement("canvas");c.width=video.videoWidth||640;c.height=video.videoHeight||480;
 c.getContext("2d").drawImage(video,0,0,c.width,c.height);
 return new Promise(res=>c.toBlob(b=>{const r=new FileReader();r.onload=()=>res(r.result);r.readAsDataURL(b)},"image/jpeg",0.9))}

async function openCamera(video){
 const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:"user"},audio:false});
 video.srcObject=stream;await video.play();return stream}
function closeCamera(stream){try{stream&&stream.getTracks().forEach(t=>t.stop())}catch(e){}}

let settings={enabled:false,threshold:0.42,unknown_seen:0,debug_frames:false,models_present:true};
let people=[];

async function loadAll(){
 const [s,p]=await Promise.all([api("/faces/settings"),api("/faces/people")]);
 if(s.ok)settings=s.body;
 if(p.ok)people=p.body.people||[];
 render()}

async function toggleEnabled(on){
 const r=await api("/faces/settings",{method:"POST",body:JSON.stringify({enabled:on})});
 if(r.ok)settings=r.body;render()}
async function setThreshold(v){
 const r=await api("/faces/settings",{method:"POST",body:JSON.stringify({threshold:v})});
 if(r.ok)settings=r.body;render()}
async function toggleDebugFrames(on){
 const r=await api("/faces/settings",{method:"POST",body:JSON.stringify({debug_frames:on})});
 if(r.ok)settings=r.body;render()}
async function deletePerson(name){
 if(!confirm(`Delete everything enrolled for ${name}?`))return;
 await api(`/faces/people/${encodeURIComponent(name)}`,{method:"DELETE"});await loadAll()}

function statusBlock(){
 const box=el("div",{class:"fccard"},
  el("h3",{text:"Face recognition",style:"margin:0 0 10px"}),
  !settings.models_present?el("p",{class:"fchint",text:"The face models aren't installed on the server yet -- see automations/README.md."}):null,
  el("div",{class:"fcrow"},
   el("input",{type:"checkbox",class:"fcswitch",checked:settings.enabled||null}),
   el("span",{text:settings.enabled?"On -- the dashboard camera will greet people it recognizes":"Off"})),
  el("div",{class:"fcrow",style:"margin-top:10px"},
   el("span",{text:"Match threshold:"}),
   el("input",{type:"range",min:"0.2",max:"0.8",step:"0.01",value:String(settings.threshold),style:"flex:1;min-width:140px"}),
   el("span",{class:"fcscore",text:settings.threshold.toFixed(2)})),
  el("p",{class:"fchint",text:"Higher = stricter (fewer wrong matches, more \"unknown\"). Lower = looser."}),
  el("p",{class:"fchint",text:`Unrecognized faces seen so far: ${settings.unknown_seen} (nothing is stored or logged about them beyond this count).`}),
  el("div",{class:"fcrow",style:"margin-top:10px"},
   el("input",{type:"checkbox",class:"fcswitch fcdebug",checked:settings.debug_frames||null}),
   el("span",{text:"Save the last 10 camera frames for troubleshooting"})),
  el("p",{class:"fchint",text:"For diagnosing a detection problem only -- saves real frames to data/faces/debug/ on the server; turning this back off deletes them immediately. Leave it off otherwise."}));
 box.querySelector(".fcswitch").onchange=e=>toggleEnabled(e.target.checked);
 box.querySelector(".fcdebug").onchange=e=>toggleDebugFrames(e.target.checked);
 const range=box.querySelector('input[type="range"]'),label=box.querySelector(".fcscore");
 range.oninput=()=>{label.textContent=parseFloat(range.value).toFixed(2)};
 range.onchange=()=>setThreshold(parseFloat(range.value));
 return box}

function peopleBlock(){
 const box=el("div",{class:"fccard"},el("h3",{text:"Enrolled people",style:"margin:0 0 10px"}));
 if(!people.length)box.append(el("p",{class:"fchint",text:"Nobody enrolled yet -- add someone below."}));
 for(const p of people){
  box.append(el("div",{class:"fcperson"},el("b",{text:p.name}),
   el("span",{class:"fchint",text:`${p.count} photo${p.count===1?"":"s"}`}),
   el("button",{class:"fcb bad",on:()=>deletePerson(p.name)},"Delete")))}
 return box}

// ---------------- enroll from this browser's camera ----------------
const POSES=["Look straight at the camera","Turn your head slightly left","Turn your head slightly right",
 "Tilt your chin up a little","Tilt your chin down a little","Look straight ahead again","Smile!","One more, straight ahead"];

function enrollBlock(){
 const nameInput=el("input",{type:"text",placeholder:"Their name",autocomplete:"off",style:"flex:1;min-width:140px"});
 const fileInput=el("input",{type:"file",accept:"image/*",multiple:true,style:"display:none"});
 const status=el("div",{id:"fcenrollstatus"});
 const video=el("video",{id:"fcvideo",autoplay:true,muted:true,playsinline:true,hidden:true});
 const camBtn=el("button",{class:"fcb big"},"📷 Enroll from this camera (8 shots)");
 const fileBtn=el("button",{class:"fcb"},"📁 Upload photos instead");
 fileBtn.onclick=()=>fileInput.click();
 fileInput.onchange=async()=>{
  const name=nameInput.value.trim();if(!name){status.textContent="Give them a name first.";return}
  if(!fileInput.files.length)return;
  status.textContent="Reading photos…";
  const images=await Promise.all([...fileInput.files].map(f=>new Promise(res=>{const r=new FileReader();r.onload=()=>res(r.result);r.readAsDataURL(f)})));
  const r=await api("/faces/enroll",{method:"POST",body:JSON.stringify({name,images})});
  status.textContent=r.ok?enrollSummary(r.body):(r.body.detail||"Enroll failed");
  if(r.ok)await loadAll();
  fileInput.value=""};
 camBtn.onclick=async()=>{
  const name=nameInput.value.trim();if(!name){status.textContent="Give them a name first.";return}
  camBtn.disabled=true;video.hidden=false;
  let stream;
  try{stream=await openCamera(video)}catch(e){status.textContent="Couldn't open the camera.";camBtn.disabled=false;video.hidden=true;return}
  const images=[];
  for(let i=0;i<POSES.length;i++){
   status.textContent=`${POSES[i]} (${i+1}/${POSES.length})`;
   await new Promise(r=>setTimeout(r,i===0?900:1100));
   images.push(await shot(video))}
  closeCamera(stream);video.hidden=true;
  status.textContent="Saving…";
  const r=await api("/faces/enroll",{method:"POST",body:JSON.stringify({name,images})});
  status.textContent=r.ok?enrollSummary(r.body):(r.body.detail||"Enroll failed");
  if(r.ok)await loadAll();
  camBtn.disabled=false};
 const box=el("div",{class:"fccard"},el("h3",{text:"Enroll a new person",style:"margin:0 0 10px"}),
  el("div",{class:"fcrow"},nameInput),
  el("div",{class:"fcrow",style:"margin-top:8px"},camBtn,fileBtn,fileInput),
  video,status);
 return box}

function enrollSummary(r){
 let t=`Saved ${r.added} of ${r.added+r.skipped.length} photo${r.added===1?"":"s"} for ${r.name} (${r.total} total).`;
 if(r.skipped.length)t+=" Skipped: "+r.skipped.map(s=>s.reason).join(", ")+".";
 if(r.warning)t+=" "+r.warning+".";
 return t}

// ---------------- test page ----------------
function testBlock(){
 const fileInput=el("input",{type:"file",accept:"image/*",style:"display:none"});
 const result=el("div",{id:"fctestresult"});
 const video=el("video",{id:"fcvideo2",autoplay:true,muted:true,playsinline:true,hidden:true});
 const fileBtn=el("button",{class:"fcb"},"📁 Pick a photo");
 const camBtn=el("button",{class:"fcb big"},"📷 Use the camera");
 const snapBtn=el("button",{class:"fcb big",hidden:true},"Take the photo");
 let stream=null;
 fileBtn.onclick=()=>fileInput.click();
 fileInput.onchange=async()=>{
  const f=fileInput.files[0];if(!f)return;
  const r=new FileReader();r.onload=async()=>{await runTest(r.result)};r.readAsDataURL(f);fileInput.value=""};
 camBtn.onclick=async()=>{
  video.hidden=false;snapBtn.hidden=false;camBtn.hidden=true;
  try{stream=await openCamera(video)}catch(e){result.textContent="Couldn't open the camera.";video.hidden=true;snapBtn.hidden=true;camBtn.hidden=false}};
 snapBtn.onclick=async()=>{
  const img=await shot(video);
  closeCamera(stream);stream=null;video.hidden=true;snapBtn.hidden=true;camBtn.hidden=false;
  await runTest(img)};
 async function runTest(dataUrl){
  result.textContent="Checking…";
  const bytes=await (await fetch(dataUrl)).blob();
  const r=await fetch("/faces/identify",{method:"POST",headers:{"X-Token":tok()},body:bytes});
  const j=await r.json().catch(()=>({}));
  if(!r.ok){result.textContent=j.detail||"Couldn't check that photo.";return}
  if(!j.face_found){result.textContent="No face found in that photo.";return}
  if(j.score==null){result.textContent="A face, but nobody is enrolled yet to compare it to.";return}
  const pct=(j.score*100).toFixed(1);
  result.textContent=j.name==="unknown"?`Unknown (closest match scored ${pct}%, below the ${(settings.threshold*100).toFixed(0)}% threshold)`
   :`Recognized as ${j.name} (${pct}% match)`};
 return el("div",{class:"fccard"},el("h3",{text:"Test",style:"margin:0 0 10px"}),
  el("p",{class:"fchint",text:"Try a photo or the camera to see who it recognizes and the score -- use this to tune the threshold above."}),
  el("div",{class:"fcrow"},fileBtn,camBtn,snapBtn,fileInput),video,result)}

function render(){
 const c=Q("#composer");if(!c)return;
 c.textContent="";
 c.append(el("div",{id:"fcwrap"},statusBlock(),peopleBlock(),enrollBlock(),testBlock()));
 const h=Q("#list");if(h)h.textContent=""}

window.facesMount=function(){Q("#list").textContent="";loadAll()};
})();
