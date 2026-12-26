// Karu's little stage on the dashboard: a grassy mound under his feet and, after dark, a lantern beside him that
// lights him warmly from one side (his shadow falls away from it) while the rest of him dims a little, so he
// doesn't glare out of a dark night scene. Colours follow body.tod-day / tod-dusk / tod-night (dash.html sets them
// from the weather scene's real sunrise/sunset, see scene.js).
//
// Placement is measured, not guessed: the same "feet at y=234 of a 200x240 drawing" geometry as the shadow code in
// dashx.js, written as CSS variables on #foxpanel (--fx, --fy feet position, --kw drawn width) that the CSS below uses.
(()=>{
const fp=document.getElementById("foxpanel"),fb=document.getElementById("foxbox");
if(!fp||!fb)return;
const K="#1f1a17";
const HILL=`<svg viewBox="0 0 300 64" preserveAspectRatio="none" aria-hidden="true"><defs>
 <linearGradient id="kgHill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--hill1)"/><stop offset="1" stop-color="var(--hill2)"/></linearGradient></defs>
 <path d="M4 62Q30 20 150 14Q270 20 296 62Z" fill="url(#kgHill)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <path d="M40 34Q60 26 92 22" stroke="var(--hillhi)" stroke-width="3" fill="none" stroke-linecap="round" opacity=".55"/>
 <g stroke="var(--grass)" stroke-width="2.4" stroke-linecap="round" fill="none">
  <path d="M58 30l-3-9M62 29l1-10M66 30l4-8"/><path d="M118 18l-3-9M122 17l1-10M126 18l4-8"/><path d="M204 20l-3-9M208 19l1-10M212 20l4-8"/><path d="M250 33l-3-8M254 33l2-9"/>
 </g>
 <g class="kg-fl"><circle cx="96" cy="24" r="3.2" fill="#f7d36b" stroke="${K}" stroke-width="1.4"/><circle cx="232" cy="26" r="3" fill="#f39bb0" stroke="${K}" stroke-width="1.4"/></g></svg>`;
const LAMP=`<svg viewBox="0 0 70 210" aria-hidden="true">
 <path d="M24 206h22" stroke="${K}" stroke-width="9" stroke-linecap="round"/><path d="M24 206h22" stroke="#3b3640" stroke-width="5" stroke-linecap="round"/>
 <path d="M35 204V52" stroke="${K}" stroke-width="8.5" stroke-linecap="round"/><path d="M35 204V52" stroke="#4a4450" stroke-width="4.5" stroke-linecap="round"/>
 <path d="M35 54Q35 30 52 28" stroke="${K}" stroke-width="7" fill="none" stroke-linecap="round"/><path d="M35 54Q35 30 52 28" stroke="#4a4450" stroke-width="3" fill="none" stroke-linecap="round"/>
 <path d="M52 28v8" stroke="${K}" stroke-width="2.6"/>
 <path d="M42 40h20l-3 -6h-14z" fill="#3b3640" stroke="${K}" stroke-width="2.4" stroke-linejoin="round"/>
 <path d="M43 41h18l-2 26h-14z" class="kl-glass" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <path d="M52 41v26M44 54h16" stroke="${K}" stroke-width="1.6" opacity=".7"/>
 <path d="M44 67h16l-3 5h-10z" fill="#3b3640" stroke="${K}" stroke-width="2.4" stroke-linejoin="round"/></svg>`;
const CSS=`
#foxpanel{--hill1:#86c46f;--hill2:#4f8d48;--hillhi:#c9ef9a;--grass:#3c7438;--glass:#efe9d6}
body.tod-dusk #foxpanel{--hill1:#6f8a5e;--hill2:#3f5440;--hillhi:#a9c08e;--grass:#33473a;--glass:#ffd98e}
body.tod-night #foxpanel{--hill1:#2f4a43;--hill2:#17262a;--hillhi:#4f7266;--grass:#1f3530;--glass:#ffd27a}
#karuhill{position:absolute;pointer-events:none;z-index:1;left:calc(var(--fx) - var(--kw)*.8);top:calc(var(--fy) - var(--kw)*.075);width:calc(var(--kw)*1.6);height:calc(var(--kw)*.36)}
#karuhill svg,#karulamp svg{width:100%;height:100%;display:block;overflow:visible}
#karulamp{position:absolute;pointer-events:none;z-index:1;left:calc(var(--fx) - var(--kw)*.86);top:calc(var(--fy) - var(--kw)*.89);width:calc(var(--kw)*.36);height:calc(var(--kw)*1.08)}
#karulamp .kl-glass{fill:var(--glass);transition:fill 2s}
body.tod-night #karulamp .kl-glass,body.tod-dusk #karulamp .kl-glass{filter:drop-shadow(0 0 6px #ffc35a) drop-shadow(0 0 18px #ffae3d)}
/* the lantern stands on the mound's left slope (surface ~.17 kw below the feet there), its glass at (fx-.59kw, fy-.61kw) */
/* the lantern's light: a warm glow in the air and on the ground around it, screen-blended over Karu and the scene */
#karulight{position:absolute;inset:-400px;pointer-events:none;z-index:3;opacity:0;transition:opacity 2s;mix-blend-mode:screen;
 background:radial-gradient(circle at calc(var(--fx) - var(--kw)*.59 + 400px) calc(var(--fy) - var(--kw)*.61 + 400px),rgba(255,196,110,.42),rgba(255,170,80,.15) calc(var(--kw)*.5),rgba(255,160,70,0) calc(var(--kw)*1.1)),
  radial-gradient(ellipse calc(var(--kw)*.75) calc(var(--kw)*.14) at calc(var(--fx) - var(--kw)*.62 + 400px) calc(var(--fy) + var(--kw)*.16 + 400px),rgba(255,190,100,.3),rgba(255,190,100,0))}
body.tod-night #karulight{opacity:1}body.tod-dusk #karulight{opacity:.6}
/* after dark: Karu dims a little (the lantern side is lifted back up by the light above), the orange halo calms down,
   and the shadow falls away from the lantern */
#foxbox svg.karu{transition:filter 2s}
body.tod-night #foxbox svg.karu{filter:brightness(.74) saturate(.82)}
body.tod-dusk #foxbox svg.karu{filter:brightness(.88) saturate(.92)}
body.tod-night #foxglow{filter:opacity(.45)}body.tod-night #foxpool{filter:opacity(.35)}
body.tod-night #foxground,body.tod-dusk #foxground{translate:calc(var(--kw)*.28) 0;scale:1.45 1}
`;
const st=document.createElement("style");st.id="karustage-css";st.textContent=CSS;document.head.appendChild(st);
const mk=(id,html)=>{const d=document.createElement("div");d.id=id;d.innerHTML=html;return d};
const hill=mk("karuhill",HILL),lamp=mk("karulamp",LAMP),light=mk("karulight","");
fp.insertBefore(hill,fb);fp.insertBefore(lamp,fb);fp.appendChild(light);

function place(){
 const el=fb.firstElementChild;if(!el)return;
 const r=el.getBoundingClientRect(),pr=fp.getBoundingClientRect();if(!r.width)return;
 const nw=el.naturalWidth||200,nh=el.naturalHeight||240,k0=Math.min(r.width/nw,r.height/nh),dw=nw*k0,dh=nh*k0;
 const feet=el.tagName==="IMG"?r.top+(r.height+dh)/2-dh*.02:r.top+(r.height-dh)/2+234*k0;
 // ignore the bounce: measure against the resting frame (the svg box itself doesn't move, only its inner group)
 fp.style.setProperty("--fx",(r.left-pr.left+r.width/2).toFixed(1)+"px");
 fp.style.setProperty("--fy",(feet-pr.top).toFixed(1)+"px");
 fp.style.setProperty("--kw",dw.toFixed(1)+"px")}
let t=0;const soon=()=>{clearTimeout(t);t=setTimeout(place,120)};
addEventListener("resize",soon);
new MutationObserver(soon).observe(document.body,{attributes:true,attributeFilter:["class"]});   // overlays open/close, tod changes
new MutationObserver(soon).observe(fb,{childList:true});
setInterval(place,3000);place();
window.KaruStage={place};
})();
