(()=>{
const Q=s=>document.querySelector(s);
const gv=k=>{try{return localStorage[k]||""}catch(e){return""}};
const sv=(k,v)=>{try{localStorage[k]=v}catch(e){}};
const tk=()=>gv("tok");
const esc=s=>(s||"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function mdc(s){s=esc(s).replace(/\*\*(.+?)\*\*/g,"<b>$1</b>").replace(/`([^`]+)`/g,"<code>$1</code>");const o=[];let ul=false;
 for(const l of s.split("\n")){const m=l.match(/^\s*[-*\u2022]\s+(.*)/);
  if(m){if(!ul){o.push("<ul>");ul=true}o.push("<li>"+m[1]+"</li>")}
  else{if(ul){o.push("</ul>");ul=false}if(l.trim())o.push("<p>"+l+"</p>")}}
 if(ul)o.push("</ul>");return o.join("")}
function ago(t){const s=Date.now()/1000-t;return s<60?"just now":s<3600?Math.floor(s/60)+"m ago":s<86400?Math.floor(s/3600)+"h ago":Math.floor(s/86400)+"d ago"}
const st={conv:null,model:(gv("chatModel")||"").replace(/^llama3\.2:3b$/,"")||"gemma4:e2b",speak:gv("chatSpeak")==="1",busy:false,ctl:null,models:[]};

const CSS=`.chat{display:flex;flex-direction:column;gap:8px}
.chbar{display:flex;gap:6px;align-items:center}
.chbar select{flex:1;min-width:0;background:var(--card);color:var(--tx);border:1px solid var(--line);border-radius:999px;padding:10px 12px;font:inherit;font-size:14px}
.ib{background:var(--card);color:var(--tx);border:1px solid var(--line);border-radius:999px;width:42px;height:42px;font-size:17px;cursor:pointer;flex:none;padding:0}
.ib.on{border-color:var(--acc)}
.chmsgs{height:calc(100dvh - 285px);min-height:220px;overflow-y:auto;display:flex;flex-direction:column;gap:10px;padding:4px 2px}
.cb{max-width:88%;padding:10px 13px;border-radius:18px;overflow-wrap:anywhere;font-size:15.5px}
.cb p{margin:0 0 6px}.cb p:last-child{margin:0}.cb ul{margin:0 0 6px;padding-left:20px}
.cb.user{align-self:flex-end;background:var(--acc);color:var(--acc2);border-bottom-right-radius:6px}
.cb.assistant{align-self:flex-start;background:var(--card);border:1px solid var(--line);border-bottom-left-radius:6px}
.cb code{background:var(--chip);padding:1px 5px;border-radius:5px;font-size:.9em}
.cerr{color:var(--bad);font-size:13px;margin-top:6px}
.chempty{margin:auto;text-align:center;color:var(--mut);padding:20px}
.chin{display:flex;gap:6px;align-items:flex-end}
.chin textarea{flex:1;min-height:42px;max-height:140px;border-radius:21px;padding:10px 14px;resize:none}
.chin .send{background:var(--acc);color:var(--acc2);border-color:var(--acc);font-weight:700}
.dots i{display:inline-block;width:7px;height:7px;margin:0 2px;border-radius:50%;background:var(--mut);animation:p 1.1s infinite}
.dots i:nth-child(2){animation-delay:.2s}.dots i:nth-child(3){animation-delay:.4s}
#chToast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:var(--tx);color:var(--bg);padding:10px 16px;border-radius:12px;font-size:14px;max-width:88vw;opacity:0;pointer-events:none;transition:opacity .2s;z-index:50}
#chToast.show{opacity:1}
.cnote{color:var(--mut);font-size:12px;margin-top:6px}
.cbtns{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.cbtn{background:var(--bg);color:var(--tx);border:1px solid var(--line);border-radius:999px;padding:8px 14px;font-size:14px;cursor:pointer}
.sheet h3{margin:0 0 10px}.sheet{max-height:80vh;overflow-y:auto}
.hrow{display:flex;gap:6px;margin-bottom:6px}
.hrow button:first-child{flex:1;text-align:left;background:var(--bg);color:var(--tx);border:1px solid var(--line);border-radius:12px;padding:10px;font:inherit;cursor:pointer}
.hrow small{display:block;color:var(--mut);font-size:12px}
.hrow button:last-child{background:none;border:0;font-size:16px;cursor:pointer;color:var(--tx)}
.sheet .row{margin-top:10px}`;

function css(){if(Q("#chCss"))return;const s=document.createElement("style");s.id="chCss";s.textContent=CSS;document.head.appendChild(s)}
function toast(t){let e=Q("#chToast");if(!e){e=document.createElement("div");e.id="chToast";document.body.appendChild(e)}e.textContent=t;e.className="show";clearTimeout(toast.t);toast.t=setTimeout(()=>e.className="",3800)}
function dlg(id){let d=Q("#"+id);if(!d){d=document.createElement("dialog");d.id=id;d.className="sheet";document.body.appendChild(d)}return d}
async function api(path,opt){opt=opt||{};
 const r=await fetch(path,{...opt,headers:{"Content-Type":"application/json","X-Token":tk()}});
 if(r.status===401){const m=Q("#tokmsg");if(m)m.textContent="Token missing or rejected. Paste it again.";Q("#dlg").showModal();throw new Error("auth")}
 if(!r.ok)throw new Error("HTTP "+r.status);return r}

function plain(s){return s.replace(/https?:\/\/\S+/g,"link").replace(/[*_`#>]/g,"")}
function speakText(t){if(window.piperSpeak){window.piperSpeak(t);return}if(typeof t!=="string")return;if(!window.speechSynthesis)return toast("This browser has no speech output");
 speechSynthesis.cancel();const parts=plain(t).match(/[^.!?\n]+[.!?]*/g)||[];let buf="";const q=[];
 for(const p of parts){if((buf+p).length>180){if(buf)q.push(buf);buf=p}else buf+=p}if(buf)q.push(buf);
 q.forEach(x=>{if(x.trim())speechSynthesis.speak(new SpeechSynthesisUtterance(x.trim()))})}
window.chatNote=t=>{const bs=document.querySelectorAll("#chMsgs .cb.assistant"),b=bs[bs.length-1];
 if(!b){toast(t);return}const d=document.createElement("div");d.className="cnote";d.textContent="🔈 "+t;b.appendChild(d);sc()};
function stopSpeak(){if(window.piperStop)window.piperStop();try{speechSynthesis.cancel()}catch(e){}}
// cut Karu off: his voice, and the reply still being written (wake.js on "stop" / "hey Karu ...", a tap on him)
window.chatStop=()=>{stopSpeak();if(st.busy&&st.ctl)st.ctl.abort()};
// call mode (call.js): its turns in this conversation, as bubbles
window.chatCall={
 conv:async()=>{if(!st.conv){const r=await (await api("/chat/convs",{method:"POST",body:JSON.stringify({model:st.model})})).json();st.conv=r.id;sv("chatConv",r.id)}return st.conv},
 add:(role,text)=>{const em=Q("#chMsgs .chempty");if(em)em.remove();const d=bubble(role,text);sc();return d},
 set:(d,text)=>{d.innerHTML=mdc(text);sc()}};

const sc=()=>{const m=Q("#chMsgs");if(m)m.scrollTop=m.scrollHeight};
function bubble(role,text){const d=document.createElement("div");d.className="cb "+role;
 d.innerHTML=role==="user"?esc(text).replace(/\n/g,"<br>"):mdc(text);Q("#chMsgs").appendChild(d);return d}
function hello(){Q("#chMsgs").innerHTML='<div class="chempty">Say something or type below.<br><small>Replies are generated locally on your server.</small></div>'}

async function openConv(id){const r=await (await api("/chat/convs/"+id)).json();st.conv=id;
 if(r.conv.model&&st.models.some(m=>m.name===r.conv.model)){st.model=r.conv.model;Q("#chModel").value=st.model}
 const box=Q("#chMsgs");box.innerHTML="";r.msgs.forEach(m=>bubble(m.role,m.content));if(!r.msgs.length)hello();sc();sv("chatConv",id)}

async function showHist(){const d=await (await api("/chat/convs")).json();const dl=dlg("chHistDlg");
 dl.innerHTML=`<h3>History</h3>`+(d.length?d.map(c=>`<div class="hrow"><button data-o="${c.id}">${esc(c.title)}<small>${ago(c.updated)}</small></button><button data-d="${c.id}" aria-label="Delete">🗑</button></div>`).join(""):'<p class="hint">No conversations yet.</p>')+`<div class="row"><button class="go" data-x>Close</button></div>`;
 dl.onclick=async e=>{const o=e.target.closest("[data-o]");if(o){dl.close();try{await openConv(o.dataset.o)}catch(x){}return}
  const x=e.target.closest("[data-d]");if(x){if(!confirm("Delete this conversation?"))return;
   try{await api("/chat/convs/"+x.dataset.d,{method:"DELETE"})}catch(z){return}
   if(st.conv===x.dataset.d){st.conv=null;sv("chatConv","");hello()}showHist();return}
  if(e.target.closest("[data-x]"))dl.close()};
 dl.showModal()}

// One share button per memory, the same three positions everywhere in Karu (users.py): only its owner moves it;
// Home's memories (said at the dashboard) are everyone's.
const SHARE=[["private","🔒","Private"],["home","🏠","Home"],["all","🌐","Everyone"]];
function shareBtn(m){if(m.owner==="home")return `<button style="cursor:default" title="The house's: everyone sees it">🏠 House</button>`;
 if(!m.mine)return `<button style="cursor:default" title="Shared with you">${esc(m.owner_name)}'s</button>`;
 const i=Math.max(0,SHARE.findIndex(x=>x[0]===m.share)),n=SHARE[(i+1)%3];
 return `<button data-s="${m.id}" data-to="${n[0]}" title="Who sees it: ${SHARE[i][2]}. Tap for ${n[2]}">${SHARE[i][1]} ${SHARE[i][2]}</button>`}
async function showMem(){const d=await (await api("/chat/memory")).json();const dl=dlg("chMemDlg");
 dl.innerHTML=`<h3>🧠 What I remember</h3><p class="hint">Say or type "remember that …" to add one. Yours start 🔒 private; tap the button to share it with 🏠 Home (the dashboard) or 🌐 everyone.</p>`
 +(d.length?d.map(m=>`<div class="hrow"><button style="cursor:default">${esc(m.text)}<small>${esc(m.source)}</small></button>${shareBtn(m)}${m.can_forget?`<button data-d="${m.id}" aria-label="Delete">🗑</button>`:""}</div>`).join(""):'<p class="hint">Nothing yet.</p>')
 +`<input id="chMemIn" placeholder="Add something to remember" style="margin-top:8px"><div class="row"><button class="go" data-a>Add</button><button class="go" data-x style="margin-left:6px">Close</button></div>`;
 dl.onclick=async e=>{const x=e.target.closest("[data-d]");if(x){try{await api("/chat/memory/"+x.dataset.d,{method:"DELETE"})}catch(z){return}showMem();return}
  const sh=e.target.closest("[data-s]");if(sh){try{await api("/chat/memory/"+sh.dataset.s,{method:"PATCH",body:JSON.stringify({share:sh.dataset.to})})}catch(z){return}showMem();return}
  if(e.target.closest("[data-a]")){const v=Q("#chMemIn").value.trim();if(v){try{await api("/chat/memory",{method:"POST",body:JSON.stringify({text:v})})}catch(z){return}showMem()}return}
  if(e.target.closest("[data-x]"))dl.close()};
 dl.showModal()}

async function send(){
 if(st.busy){if(st.ctl)st.ctl.abort();return}
 const ta=Q("#chText");const t=ta.value.trim();if(!t)return;
 stopSpeak();
 if(!tk()){Q("#dlg").showModal();return}
 try{if(!st.conv){const r=await (await api("/chat/convs",{method:"POST",body:JSON.stringify({model:st.model})})).json();st.conv=r.id;sv("chatConv",r.id)}}catch(e){return}
 const box=Q("#chMsgs");const em=box.querySelector(".chempty");if(em)em.remove();
 bubble("user",t);ta.value="";ta.style.height="";
 const b=bubble("assistant","");b.innerHTML='<span class="dots"><i></i><i></i><i></i></span>';sc();
 st.busy=true;Q("#chSend").textContent="■";st.ctl=new AbortController();
 let acc="";
 // spoken as it streams in: Karu starts on the first sentence while the rest is still being written
 const spoken=!!window.voiceTurn,want=st.speak||spoken,live=want&&window.piperLive?window.piperLive():null;window.voiceTurn=false;let talking=false;
 try{
  const go=()=>api(`/chat/convs/${st.conv}/send`,{method:"POST",body:JSON.stringify({text:t,model:st.model,voice:spoken}),signal:st.ctl.signal});
  let r;try{r=await go()}catch(e){if(e.message!=="HTTP 404")throw e;   // (a chat that isn't this user's, e.g. after a new token: start a new one)
   const n=await (await api("/chat/convs",{method:"POST",body:JSON.stringify({model:st.model})})).json();st.conv=n.id;sv("chatConv",n.id);r=await go()}
  const rd=r.body.getReader();const dec=new TextDecoder();let buf="";
  for(;;){const {value,done}=await rd.read();if(done)break;buf+=dec.decode(value,{stream:true});
   let i;while((i=buf.indexOf("\n"))>=0){const line=buf.slice(0,i);buf=buf.slice(i+1);if(!line.trim())continue;
    const j=JSON.parse(line);
    if(j.filler&&live){live.add(j.filler+" ");if(!talking){talking=true;speakText(live)}}   // "Let me look that up.": said, not shown
    if(j.t){acc+=j.t;b.innerHTML=mdc(acc);sc();if(live){live.add(j.t);if(!talking){talking=true;speakText(live)}}}
    if(j.err){b.innerHTML=mdc(acc)+`<div class="cerr">${esc(j.err)}</div>`}
    if(j.buttons&&j.buttons.length){const wrap=document.createElement("div");wrap.className="cbtns";
     for(const x of j.buttons){const btn=document.createElement("button");btn.className="cbtn";btn.textContent=x.label||x.value;
      btn.onclick=()=>{if(st.busy)return;Q("#chText").value=x.value||x.label||"";send()};wrap.appendChild(btn)}
     b.appendChild(wrap);sc()}}}
 }catch(e){
  if(e.name==="AbortError"){if(!acc)b.innerHTML="<i>Stopped</i>";stopSpeak()}
  else if(e.message==="auth"){b.remove()}
  else{b.innerHTML=mdc(acc)+'<div class="cerr">Connection problem. Try again.</div>'}}
 st.busy=false;Q("#chSend").textContent="➤";st.ctl=null;
 if(live)live.end();else if(want&&acc)speakText(acc);
}

window.chatMount=async function(){
 css();Q("#list").innerHTML="";
 Q("#composer").innerHTML=`<div class="chat">
 <div class="chbar"><button class="ib" id="chHist" aria-label="History">☰</button><select id="chModel" aria-label="Model"></select><button class="ib" id="chMemB" aria-label="Memory">🧠</button><button class="ib" id="chNew" aria-label="New chat">＋</button></div>
 <div class="chmsgs" id="chMsgs"></div>
 <div class="chin"><button class="ib" id="chMic" aria-label="Microphone">🎙</button><textarea id="chText" rows="1" placeholder="Message…"></textarea><button class="ib ${st.speak?"on":""}" id="chSpk" aria-label="Speak answers">${st.speak?"🔊":"🔇"}</button><button class="ib send" id="chSend" aria-label="Send">➤</button></div></div>`;
 Q("#chHist").onclick=()=>showHist().catch(()=>{});
 Q("#chMemB").onclick=()=>showMem().catch(()=>{});
 Q("#chNew").onclick=()=>{if(st.busy)return;st.conv=null;sv("chatConv","");hello();Q("#chText").focus()};
 Q("#chSend").onclick=send;
 Q("#chMic").onclick=()=>window.micToggle?window.micToggle():toast(window.isSecureContext?"Voice input arrives in the next step (local Whisper).":"The microphone is blocked on plain http. It needs the HTTPS address, which is the next step.");
 Q("#chSpk").onclick=()=>{st.speak=!st.speak;sv("chatSpeak",st.speak?"1":"0");stopSpeak();const b=Q("#chSpk");b.textContent=st.speak?"🔊":"🔇";b.classList.toggle("on",st.speak);toast(st.speak?"Answers will be spoken":"Spoken answers off")};
 const ta=Q("#chText");
 ta.oninput=()=>{ta.style.height="auto";ta.style.height=Math.min(ta.scrollHeight,140)+"px"};
 ta.onkeydown=e=>{if(e.key==="Enter"&&(e.ctrlKey||e.metaKey)){e.preventDefault();send()}};
 Q("#chModel").onchange=e=>{st.model=e.target.value;sv("chatModel",st.model);const m=st.models.find(x=>x.name===st.model);if(m&&m.gb>3.5)toast("Bigger model: slower replies and more RAM")};
 try{st.models=await (await api("/chat/models")).json()}catch(e){st.models=[]}
 const sel=Q("#chModel");sel.innerHTML=st.models.map(m=>`<option value="${esc(m.name)}">${esc(m.name)} · ${m.gb} GB</option>`).join("")||'<option>no models</option>';
 if(!st.models.some(m=>m.name===st.model)&&st.models.length)st.model=(st.models.find(m=>m.name==="gemma4:e2b")||st.models[0]).name;
 sel.value=st.model;
 const last=gv("chatConv");
 if(last){try{await openConv(last)}catch(e){hello()}}else hello();
};
})();
