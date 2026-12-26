(()=>{
const Q=s=>document.querySelector(s);
const esc=s=>(s||"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const s=document.createElement("style");s.textContent=`
.mpill{margin-left:auto;margin-right:6px;background:var(--chip);color:var(--tx);border:0;border-radius:999px;padding:6px 10px;font:inherit;font-size:12px;cursor:pointer;white-space:nowrap}
.msel{flex:1;min-width:0;background:var(--bg);color:var(--tx);border:1px solid var(--line);border-radius:999px;padding:9px 12px;font:inherit;font-size:14px}
.ans pre{white-space:pre-wrap;background:var(--bg);padding:8px;border-radius:8px;font-size:12px;overflow-x:auto}
#mDlg h3{margin:0 0 8px}.mrow{display:flex;align-items:center;gap:8px;padding:8px 0;border-bottom:1px solid var(--line)}
.mrow span{flex:1;overflow-wrap:anywhere}.mrow small{display:block;color:var(--mut)}
.mrow button{background:var(--chip);color:var(--tx);border:0;border-radius:999px;padding:6px 12px;font:inherit;font-size:13px;cursor:pointer}`;
document.head.appendChild(s);
const tk=()=>{try{return localStorage.tok||""}catch(e){return""}};
window.MODELS=[];window.LOADED=[];window.AVAIL=0;

window.fillModelSel=()=>{const el=Q("#msel");if(!el)return;
 let keep=el.value;if(!keep){try{keep=model}catch(e){}}if(!keep){try{keep=cur.defaultModel}catch(e){}}
 const L=new Set(window.LOADED.map(x=>x.name));
 el.innerHTML=window.MODELS.map(m=>`<option value="${esc(m.name)}">${L.has(m.name)?"● ":""}${esc(m.name)} · ${m.gb} GB</option>`).join("");
 el.value=keep;if(el.value!==keep&&el.options.length){let d="";try{d=cur.defaultModel}catch(e){}el.value=d;if(el.value!==d)el.selectedIndex=0}};

async function status(){try{const d=await (await fetch("/models/status")).json();
 window.MODELS=d.installed;window.LOADED=d.loaded;window.AVAIL=d.avail_gb;
 const p=Q("#mpill");if(p)p.textContent=(d.loaded.length?"🟢 "+d.loaded.length:"⚪ 0")+" · "+d.avail_gb+" GB free";
 window.fillModelSel()}catch(e){}}

function dlg(){let d=Q("#mDlg");if(!d){d=document.createElement("dialog");d.id="mDlg";document.body.appendChild(d)}return d}
function left(u){const t=Date.parse(u);if(!t||t<Date.now())return"";const m=Math.round((t-Date.now())/60000);return m>600?"stays loaded":"unloads in ~"+m+" min"}
function showModels(){const d=dlg();
 d.innerHTML=`<h3>Models in memory</h3><p class="hint">${window.AVAIL} GB RAM free. At most 2 models stay loaded; loading a third drops the oldest.</p>`
 +(window.LOADED.length?window.LOADED.map(m=>`<div class="mrow"><span>${esc(m.name)}<small>${m.gb} GB · ${left(m.until)}</small></span><button data-u="${esc(m.name)}">Unload</button></div>`).join(""):'<p class="hint">Nothing loaded. The next request loads a model (takes a few seconds).</p>')
 +`<div class="row"><button class="go" data-x>Close</button></div>`;
 d.onclick=async e=>{const u=e.target.closest("[data-u]");
  if(u){if(!tk()){d.close();Q("#dlg").showModal();return}
   try{await fetch("/models/unload",{method:"POST",headers:{"Content-Type":"application/json","X-Token":tk()},body:JSON.stringify({name:u.dataset.u})})}catch(x){}
   await new Promise(r=>setTimeout(r,800));await status();showModels();return}
  if(e.target.closest("[data-x]"))d.close()};
 d.showModal()}
document.addEventListener("click",e=>{if(e.target.closest("#mpill"))showModels()});

window.runAgent=async()=>{const q=Q("#q").value.trim();if(!q)return;
 const t=tk();if(!t){Q("#dlg").showModal();return}
 const b=Q("#go");b.disabled=true;
 try{const payload={kind:cur.kind,question:q,model:Q("#msel").value};
  const p=Q("#proj");if(p&&p.value.trim())payload.project=p.value.trim();
  const f=Q("#hfiles");
  if(f&&f.files.length){payload.files=[];
   for(const file of f.files){b.textContent="Uploading…";
    const r=await fetch("/health/upload?name="+encodeURIComponent(file.name),{method:"POST",headers:{"X-Token":t},body:file});
    if(r.status===401)throw new Error("token rejected");if(!r.ok)throw new Error("upload failed ("+r.status+")");
    payload.files.push((await r.json()).name)}}
  const r=await fetch("/api/run",{method:"POST",headers:{"Content-Type":"application/json","X-Token":t},body:JSON.stringify(payload)});
  if(r.status===401){try{delete localStorage.tok}catch(e){}Q("#tokmsg").textContent="That token was rejected. Paste it again.";Q("#dlg").showModal()}
  else if(!r.ok){alert("Server error "+r.status)}
  else{Q("#q").value="";if(f)f.value="";last="";await load()}
 }catch(e){alert("Problem: "+e.message)}
 b.disabled=false;b.textContent="Run"};

window.extras=()=>{const ta=Q("#q");if(!ta)return;
 if(cur.id==="code")ta.insertAdjacentHTML("afterend",'<input id="proj" placeholder="Project folder name (optional)" style="margin-top:8px">');
 if(cur.id==="health")ta.insertAdjacentHTML("afterend",'<input id="hfiles" type="file" multiple accept=".pdf,.csv,.txt,.md,.xlsx" style="margin-top:8px;padding:8px"><p class="hint" style="margin:6px 0 0">Files go only to your server, into a private folder.</p>')};

window.extraBody=r=>{let h="";const fs=r.files?Object.entries(r.files):[];
 if(fs.length)h+=`<details><summary>Files (${fs.length})</summary>`+fs.map(([n,c])=>`<div class="meta" style="margin-top:8px">${esc(n)}</div><pre>${esc(c)}</pre>`).join("")+`</details>`;
 if(r.log)h+=`<details><summary>Run log</summary><pre>${esc(r.log)}</pre></details>`;
 return h?`<div class="ans" style="border:0;padding:0">${h}</div>`:""};

status();setInterval(()=>{if(!document.hidden)status()},10000);
})();
