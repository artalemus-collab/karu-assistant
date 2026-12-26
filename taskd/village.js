// The family on Karu's stage: a little street behind his mound -- Work on the left, Home and Friends on the right --
// with one small avatar per person (Home Assistant's person.* entities, from /dash/people). Each avatar stands at the
// door of the building whose zone they're in (home; a zone named like "work"/"office"; a zone named like "friend"),
// and walks there along the road when that changes, passing behind Karu. Out anywhere else, they stroll up and down
// the road with "out · 3.2 km" over their head. At home they sit on a bench by the door, and now and then get up,
// potter about the yard and sit down again.
//
// Data: dash.html's loadPeople() fires a "dash-people" event with the /dash/people JSON every 30 s; nothing here polls.
// (The phone app's main screen, /phone/stage, fires the same event with glance.py's people, which carry km, not lat/lon.)
// Placement follows Karu: karustage.js writes --fx/--fy (his feet) and --kw (his drawn width) on #foxpanel, and every
// size below is a fraction of --kw. If the stage is too narrow (an overlay open), the street hides itself.
// Night: lit windows where someone is in, chimney smoke at home; colours follow body.tod-day/dusk/night like the mound.
// Effects: Off or reduced motion: no walking, avatars just appear at their spot.
// And the family dog, if config.json names one: see "The dog" below.
(()=>{
const fp=document.getElementById("foxpanel"),fb=document.getElementById("foxbox");
if(!fp||!fb)return;
const K="#1f1a17",NS="http://www.w3.org/2000/svg";

// ---------- art (same thick-outline cartoon style as Karu and his lantern) ----------
const HOME=`<svg viewBox="0 0 120 112" aria-hidden="true">
 <g class="smoke"><circle cx="88" cy="12" r="5"/><circle cx="88" cy="12" r="6"/><circle cx="88" cy="12" r="5"/></g>
 <path d="M82 40V16h12v24" fill="var(--v-chim)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <path d="M14 50h92v58H14z" fill="var(--v-hwall)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <path d="M4 54L60 12l56 42" fill="var(--v-hroof)" stroke="${K}" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round"/>
 <path d="M18 51L60 20l42 31" fill="none" stroke="var(--v-hroofhi)" stroke-width="3" stroke-linecap="round" opacity=".55"/>
 <circle cx="60" cy="38" r="6.5" class="win" stroke="${K}" stroke-width="2.2"/>
 <rect x="22" y="64" width="20" height="17" rx="2" class="win" stroke="${K}" stroke-width="2.4"/><path d="M32 64v17M22 72.5h20" stroke="${K}" stroke-width="1.5" opacity=".7"/>
 <rect x="78" y="64" width="20" height="17" rx="2" class="win" stroke="${K}" stroke-width="2.4"/><path d="M88 64v17M78 72.5h20" stroke="${K}" stroke-width="1.5" opacity=".7"/>
 <path d="M50 108V80a10 10 0 0 1 20 0v28z" fill="var(--v-door)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <circle cx="65" cy="95" r="1.8" fill="${K}"/>
 <path d="M60 66c-2-3-6-1-4 2l4 4 4-4c2-3-2-5-4-2z" fill="#f08a7e" stroke="${K}" stroke-width="1.3"/>
 <path d="M18 108h10v-7H18zM92 108h10v-7H92z" fill="#c9774f" stroke="${K}" stroke-width="2" stroke-linejoin="round"/>
 <path d="M23 101q-4-6 0-10q4 4 0 10zM97 101q-4-6 0-10q4 4 0 10z" fill="var(--v-leaf)" stroke="${K}" stroke-width="1.6"/></svg>`;
const WORK=`<svg viewBox="0 0 100 152" aria-hidden="true">
 <path d="M70 14V2M70 2l8 3-8 3" stroke="${K}" stroke-width="2.2" fill="var(--v-flag)" stroke-linejoin="round"/>
 <path d="M12 22h76v128H12z" fill="var(--v-wwall)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <path d="M7 13h86v12H7z" fill="var(--v-wcap)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <text x="50" y="22.5" text-anchor="middle" font-size="9" font-weight="800" letter-spacing="1.5" fill="var(--v-sign)" font-family="system-ui,sans-serif">WORK</text>
 <g stroke="${K}" stroke-width="2">
  ${[34,56,78,100].map(y=>[21,43,65].map(x=>`<rect x="${x}" y="${y}" width="14" height="14" rx="1.5" class="win"/>`).join("")).join("")}</g>
 <path d="M36 150v-26h28v26z" fill="var(--v-glass)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/><path d="M50 124v26" stroke="${K}" stroke-width="2"/>
 <path d="M30 124h40" stroke="${K}" stroke-width="3" stroke-linecap="round"/></svg>`;
const FRIEND=`<svg viewBox="0 0 132 108" aria-hidden="true">
 <path d="M18 106V76" stroke="${K}" stroke-width="7" stroke-linecap="round"/><path d="M18 106V76" stroke="#8a5a3c" stroke-width="3.4" stroke-linecap="round"/>
 <circle cx="18" cy="62" r="17" fill="var(--v-tree)" stroke="${K}" stroke-width="2.6"/><path d="M9 56q4-7 11-7" stroke="var(--v-treehi)" stroke-width="3" fill="none" stroke-linecap="round"/>
 <path d="M44 56h80v50H44z" fill="var(--v-fwall)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <path d="M38 60Q40 22 84 18Q128 22 130 60z" fill="var(--v-froof)" stroke="${K}" stroke-width="2.8" stroke-linejoin="round"/>
 <path d="M50 52Q56 30 84 26" stroke="var(--v-froofhi)" stroke-width="3" fill="none" stroke-linecap="round" opacity=".55"/>
 <circle cx="104" cy="76" r="9" class="win" stroke="${K}" stroke-width="2.4"/><path d="M104 67v18M95 76h18" stroke="${K}" stroke-width="1.5" opacity=".7"/>
 <path d="M58 106V82q0-8 9-8h2q9 0 9 8v24z" fill="var(--v-fdoor)" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
 <circle cx="73" cy="92" r="1.8" fill="${K}"/>
 <rect x="62" y="40" width="44" height="13" rx="6.5" fill="#fff6e4" stroke="${K}" stroke-width="2"/>
 <text x="84" y="49.5" text-anchor="middle" font-size="8" font-weight="800" letter-spacing=".5" fill="#6c4f8f" font-family="system-ui,sans-serif">FRIENDS</text></svg>`;
// The dog (side view, facing right): standing, and lying asleep by the door
const COAT="#e9c07a",SHADE="#c8975a",LIGHT="#f7dfab";
const dleg=(x,c,col)=>`<g class="dleg ${c}" style="transform-origin:${x}px 38px"><path d="M${x} 38v18" stroke="${K}" stroke-width="8.5" stroke-linecap="round"/>
 <path d="M${x} 38v18" stroke="${col}" stroke-width="5" stroke-linecap="round"/><ellipse cx="${x+1.5}" cy="58" rx="4.6" ry="2.8" fill="${K}"/></g>`;
const DOG=`<svg viewBox="0 0 92 64" aria-hidden="true"><ellipse cx="44" cy="60" rx="30" ry="3.4" fill="rgba(0,0,0,.3)"/>
 <g class="dstand">
  <g class="dtail"><path d="M17 27Q6 22 8 9" stroke="${K}" stroke-width="7.5" fill="none" stroke-linecap="round"/><path d="M17 27Q6 22 8 9" stroke="${COAT}" stroke-width="4" fill="none" stroke-linecap="round"/></g>
  ${dleg(24,"d2",SHADE)}${dleg(57,"d1",SHADE)}
  <path d="M15 31Q15 20 32 20H52Q65 20 66 31Q66 44 52 44H30Q15 44 15 31Z" fill="${COAT}" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
  <path d="M27 41Q40 44.5 53 41" stroke="${LIGHT}" stroke-width="3" fill="none" stroke-linecap="round" opacity=".8"/>
  ${dleg(31,"d1",COAT)}${dleg(63,"d2",COAT)}
  <g class="dhead">
   <circle cx="68" cy="18" r="11.5" fill="${COAT}" stroke="${K}" stroke-width="2.6"/>
   <path d="M71 13Q87 11 88 20Q88 27 76 27Z" fill="${LIGHT}" stroke="${K}" stroke-width="2.4" stroke-linejoin="round"/>
   <path d="M80 27q1 6 4.5 2.4" fill="#f08a9a" stroke="${K}" stroke-width="1.3"/>
   <ellipse cx="87" cy="17" rx="3" ry="2.4" fill="${K}"/>
   <circle cx="71" cy="14" r="2" fill="${K}"/><circle cx="71.7" cy="13.3" r=".7" fill="#fff"/>
   <path d="M62 8Q54 10 56 23Q61 26 64 21Q66 13 62 8Z" fill="${SHADE}" stroke="${K}" stroke-width="2.2" stroke-linejoin="round"/>
   <path d="M58 27Q63 31.5 70 29" stroke="#d9614c" stroke-width="4.5" fill="none" stroke-linecap="round"/><circle cx="64" cy="31.5" r="2.2" fill="#f7c948" stroke="${K}" stroke-width="1.2"/></g></g>
 <g class="dlie"><g class="dbreath">
  <path d="M15 54Q4 57 6 48" stroke="${K}" stroke-width="7" fill="none" stroke-linecap="round"/><path d="M15 54Q4 57 6 48" stroke="${COAT}" stroke-width="3.6" fill="none" stroke-linecap="round"/>
  <path d="M12 50Q12 38 32 38H54Q66 38 66 50Q66 60 54 60H24Q12 60 12 50Z" fill="${COAT}" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
  <ellipse cx="76" cy="58.5" rx="9" ry="3.4" fill="${COAT}" stroke="${K}" stroke-width="2.2"/>
  <circle cx="69" cy="47" r="10.5" fill="${COAT}" stroke="${K}" stroke-width="2.6"/>
  <path d="M72 44Q86 43 86 50Q86 56 75 55Z" fill="${LIGHT}" stroke="${K}" stroke-width="2.4" stroke-linejoin="round"/>
  <ellipse cx="85.5" cy="47.5" rx="2.6" ry="2" fill="${K}"/><path d="M68 44.5q3 2.4 6 0" stroke="${K}" stroke-width="1.8" fill="none" stroke-linecap="round"/>
  <path d="M63 38Q56 40 58 52Q62 54 65 50Q67 42 63 38Z" fill="${SHADE}" stroke="${K}" stroke-width="2.2" stroke-linejoin="round"/></g>
  <text class="dz" x="78" y="34" font-size="11" font-weight="800" fill="#c9d2ff" stroke="${K}" stroke-width=".8" font-family="system-ui,sans-serif">z</text></g></svg>`;
// hair styles: drawn behind the head (back) and over it (front)
const HAIR=[
 {back:"",front:"M15 28Q13 10 30 10Q47 10 45 28Q41 19 35 21Q31 14 26 21Q20 18 15 28Z"},
 {back:"M14 30Q12 9 30 9Q48 9 46 30V41Q42 44 38 41V30H22V41Q18 44 14 41Z",front:"M16 27Q17 11 30 11Q43 11 44 27Q37 19 30 22Q24 18 16 27Z"},
 {back:"",front:"M14 27Q14 9 30 9Q46 9 46 27Q46 22 42 22Q38 15 30 15Q22 15 18 22Q14 22 14 27ZM24 10Q30 2 36 10"},
 {back:"M17 24Q12 36 16 44Q20 40 19 30ZM43 24Q48 36 44 44Q40 40 41 30Z",front:"M15 27Q15 10 30 10Q45 10 45 27Q38 17 30 17Q22 17 15 27Z"}];
const LOOK=[{top:"#3fb6a8",pants:"#3b4a6b",hair:"#3a2a22",skin:"#f2c7a5",h:0},{top:"#f08a7e",pants:"#4a3f5c",hair:"#5b3a2a",skin:"#f4cdb0",h:1},
 {top:"#9b8cf0",pants:"#2f4a43",hair:"#d9a441",skin:"#e8b48f",h:2},{top:"#f7c948",pants:"#3b3640",hair:"#1f1a17",skin:"#c98d68",h:3}];
const CFG=window.KARU_HOME||{},WHO=Object.fromEntries((CFG.people||[]).map((n,i)=>[n,i])),DOGNAME=CFG.dog||"";   // each person keeps their own look whatever the names sort to (others: by name order)
function avatarSvg(L){const H=HAIR[L.h%HAIR.length],leg=x=>`<g class="vleg" style="transform-origin:${x}px 70px">
  <path d="M${x} 70v21" stroke="${K}" stroke-width="9" stroke-linecap="round"/><path d="M${x} 70v21" stroke="${L.pants}" stroke-width="5" stroke-linecap="round"/>
  <ellipse cx="${x+1.5}" cy="93" rx="5.5" ry="3.2" fill="${K}"/></g>`,
 arm=(x,s)=>`<g class="varm" style="transform-origin:${x}px 52px"><path d="M${x} 52Q${x+s*4} 61 ${x+s*2} 68" stroke="${K}" stroke-width="8" fill="none" stroke-linecap="round"/>
  <path d="M${x} 52Q${x+s*4} 61 ${x+s*2} 68" stroke="${L.top}" stroke-width="4.4" fill="none" stroke-linecap="round"/><circle cx="${x+s*2}" cy="69" r="3.4" fill="${L.skin}" stroke="${K}" stroke-width="1.8"/></g>`;
 return `<svg viewBox="0 0 60 100" aria-hidden="true"><ellipse cx="30" cy="96" rx="15" ry="3.2" fill="rgba(0,0,0,.32)"/>
 <g class="vbench"><path d="M16 86v10M44 86v10" stroke="${K}" stroke-width="3.4" stroke-linecap="round"/>
  <rect x="13" y="56" width="34" height="26" rx="4" fill="var(--v-bench)" stroke="${K}" stroke-width="2.4"/><path d="M14 65h32M14 73h32" stroke="${K}" stroke-width="1.4" opacity=".55"/>
  <rect x="9" y="81" width="42" height="6" rx="2.5" fill="var(--v-bench)" stroke="${K}" stroke-width="2.4"/></g>
 <g class="vbody">${leg(25)}${leg(35)}${arm(41,1)}
  <path d="M17 74Q15 47 30 45Q45 47 43 74Z" fill="${L.top}" stroke="${K}" stroke-width="2.6" stroke-linejoin="round"/>
  <path d="M24 47Q30 52 36 47" stroke="${K}" stroke-width="1.6" fill="none" opacity=".6"/>${arm(19,-1)}
  ${H.back?`<path d="${H.back}" fill="${L.hair}" stroke="${K}" stroke-width="2.4" stroke-linejoin="round"/>`:""}
  <circle cx="30" cy="28" r="15" fill="${L.skin}" stroke="${K}" stroke-width="2.6"/>
  <path d="${H.front}" fill="${L.hair}" stroke="${K}" stroke-width="2.4" stroke-linejoin="round"/>
  <g class="veye"><circle cx="25" cy="30" r="1.9" fill="${K}"/><circle cx="35" cy="30" r="1.9" fill="${K}"/></g>
  <ellipse cx="21.5" cy="35" rx="2.6" ry="1.6" fill="#f39bb0" opacity=".75"/><ellipse cx="38.5" cy="35" rx="2.6" ry="1.6" fill="#f39bb0" opacity=".75"/>
  <path d="M27 36Q30 38.6 33 36" stroke="${K}" stroke-width="1.6" fill="none" stroke-linecap="round"/></g></svg>`}

const CSS=`
#village{position:absolute;inset:0;pointer-events:none;z-index:1;overflow:visible;
 --v-hwall:#f3e2c3;--v-hroof:#d9614c;--v-hroofhi:#ffb08f;--v-chim:#b0705a;--v-door:#8a5a3c;--v-leaf:#5fae5a;
 --v-wwall:#8fb0cf;--v-wcap:#4f6f93;--v-sign:#fff6e4;--v-glass:#bfe3f2;--v-flag:#f7c948;
 --v-fwall:#a8dcbc;--v-froof:#7a6bc9;--v-froofhi:#b9adff;--v-fdoor:#f7c948;--v-tree:#6cbf5c;--v-treehi:#b6ea94;
 --v-win:#cfe8f5;--v-road:#d8c49a;--v-roadedge:#a8946c;--v-bench:#c08a5a}
body.tod-dusk #village{--v-hwall:#c7b49b;--v-hroof:#a8503f;--v-hroofhi:#d68a70;--v-chim:#8e5b4a;--v-door:#6e4a33;--v-leaf:#4b8a48;
 --v-wwall:#6f88a6;--v-wcap:#3f5876;--v-sign:#efe2c8;--v-glass:#8fb1c6;--v-flag:#d8ac3c;
 --v-fwall:#86b29a;--v-froof:#5f54a3;--v-froofhi:#9087d0;--v-fdoor:#d4aa3e;--v-tree:#53964a;--v-treehi:#8fc076;
 --v-win:#7f93a8;--v-road:#a8977a;--v-roadedge:#7d6e55;--v-bench:#94694a}
body.tod-night #village{--v-hwall:#6f6a62;--v-hroof:#6a3a33;--v-hroofhi:#8a5a4c;--v-chim:#5c4038;--v-door:#4a3527;--v-leaf:#2f5a3a;
 --v-wwall:#3f5068;--v-wcap:#2a384c;--v-sign:#c9c2b2;--v-glass:#34465c;--v-flag:#8a7434;
 --v-fwall:#4c6a5c;--v-froof:#3b3570;--v-froofhi:#5a538f;--v-fdoor:#7d6a2e;--v-tree:#2c5236;--v-treehi:#4a7458;
 --v-win:#26303f;--v-road:#4b4a48;--v-roadedge:#33322f;--v-bench:#5e4636}
#village.off{display:none}
#vroad{position:absolute;left:-14px;right:-14px;border-radius:999px;background:var(--v-road);box-shadow:inset 0 2px 0 var(--v-roadedge),0 0 0 2px rgba(31,26,23,.55);opacity:.92;transition:background 2s}
#village .vb{position:absolute;filter:drop-shadow(0 6px 10px rgba(0,0,0,.28))}
#village .vb svg,#village .vav svg{width:100%;height:100%;display:block;overflow:visible}
#village .win{fill:var(--v-win);transition:fill 2s}
body:is(.tod-night,.tod-dusk) #village .vb.occ .win{fill:#ffd27a;filter:drop-shadow(0 0 5px #ffb84d)}
#village .smoke{display:none}#village .vb.occ .smoke{display:block}
#village .smoke circle{fill:rgba(236,238,244,.32);filter:blur(1.6px);animation:vsmoke 5.4s linear infinite;transform-box:fill-box;transform-origin:center}
#village .smoke circle:nth-child(2){animation-delay:-1.8s}#village .smoke circle:nth-child(3){animation-delay:-3.6s}
@keyframes vsmoke{0%{transform:translate(0,22px) scale(.4);opacity:0}15%{opacity:.8}100%{transform:translate(9px,-26px) scale(1.9);opacity:0}}
/* an avatar: the outer box slides along the road (transform: translateX), the inner one flips to face the way it walks */
#village .vav{position:absolute;left:0;pointer-events:auto;cursor:pointer;will-change:transform}
#village .vav .vfig{width:100%;height:100%;transition:scale .2s}
#village .vav.left .vfig{scale:-1 1}
#village .vav .vbody{animation:vidle 3.2s ease-in-out infinite;transform-box:view-box;transform-origin:30px 96px}
@keyframes vidle{50%{transform:translateY(-1.2px) scale(1.01,.99)}}
#village .vav .veye{animation:vblink 5s infinite;transform-box:fill-box;transform-origin:center}
@keyframes vblink{0%,95%,100%{transform:none}97%{transform:scaleY(.15)}}
#village .vav .vleg,#village .vav .varm{transform-box:view-box}
/* sitting (at home, not walking): on a bench, lower, legs short as seen from the front */
#village .vav .vbench{display:none}#village .vav.sit .vbench{display:block}
#village .vav.sit .vbody{translate:0 11px}#village .vav.sit .vleg{scale:1 .5}
#village .vav.walk .vbody{animation:vbob .28s ease-in-out infinite alternate}
#village .vav.walk .vleg:nth-child(1),#village .vav.walk .varm:nth-child(4){animation:vswing .56s ease-in-out infinite alternate}
#village .vav.walk .vleg:nth-child(2),#village .vav.walk .varm:nth-child(3){animation:vswing .56s ease-in-out infinite alternate-reverse}
@keyframes vswing{from{rotate:-24deg}to{rotate:24deg}}
@keyframes vbob{to{transform:translateY(-2.4px)}}
#village .vtag{position:absolute;left:50%;bottom:100%;translate:-50% calc(-4px - var(--vk,0)*2.1em);transition:translate .4s;white-space:nowrap;text-align:center;line-height:1.15;
 font-size:var(--vfs,14px);font-weight:700;color:#f4f6fb;padding:2px 9px 3px;border-radius:999px;background:rgba(10,14,26,.62);
 border:1px solid rgba(255,255,255,.14);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}
#village .vtag i{display:inline-block;width:.55em;height:.55em;border-radius:50%;margin-right:.35em;vertical-align:.08em;border:1.5px solid ${K}}
#village .vdog .vtag{font-size:.82em;translate:-50% 2px}
#village .vtag span{display:block;font-weight:500;font-size:.82em;color:#c4cbd8}#village .vtag span:empty{display:none}
#village .vdog .dlie,#village .vdog.sleep .dstand{display:none}#village .vdog.sleep .dlie{display:block}
#village .vdog .dtail{transform-box:view-box;transform-origin:17px 27px;animation:dwag .45s ease-in-out infinite alternate}
@keyframes dwag{from{rotate:-14deg}to{rotate:24deg}}
#village .vdog.excited .dtail{animation-duration:.16s}#village .vdog.excited .vfig{animation:dhop .42s ease-in-out infinite}
@keyframes dhop{50%{translate:0 -14%}}
#village .vdog .dhead{transform-box:view-box;transform-origin:62px 28px;animation:dlook 7s ease-in-out infinite}
@keyframes dlook{0%,60%,100%{rotate:0deg}70%,85%{rotate:-7deg}}
#village .vdog .dleg{transform-box:view-box}
#village .vdog.walk .dleg.d1{animation:dswing .28s ease-in-out infinite alternate}#village .vdog.walk .dleg.d2{animation:dswing .28s ease-in-out infinite alternate-reverse}
@keyframes dswing{from{rotate:-30deg}to{rotate:30deg}}
#village .vdog .dbreath{transform-box:view-box;transform-origin:40px 60px;animation:dbreath 3.6s ease-in-out infinite}
@keyframes dbreath{50%{transform:scale(1.015,1.04)}}
#village .vdog .dz{animation:dz 3.6s ease-out infinite;transform-box:fill-box}
@keyframes dz{0%{opacity:0;transform:translate(0,4px) scale(.7)}30%{opacity:1}100%{opacity:0;transform:translate(6px,-12px) scale(1.2)}}
body.fx-off #village *,body:has(#sleep.on) #village *{animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){#village *{animation:none!important}}
`;
const st=document.createElement("style");st.id="village-css";st.textContent=CSS;document.head.appendChild(st);
const V=document.createElement("div");V.id="village";V.className="off";V.setAttribute("aria-hidden","true");
const road=document.createElement("div");road.id="vroad";V.appendChild(road);
const mkB=(kind,svg)=>{const d=document.createElement("div");d.className="vb vb-"+kind;d.innerHTML=svg;V.appendChild(d);return d};
// w/h: drawn size as a fraction of Karu's width; door: the door's x as a fraction of the building's width
const B={work:{el:mkB("work",WORK),w:.3,h:.456,door:.5},home:{el:mkB("home",HOME),w:.4,h:.373,door:.5},friend:{el:mkB("friend",FRIEND),w:.4,h:.327,door:.52}};
fp.insertBefore(V,fp.firstChild===fb?fb:fp.querySelector("#karuhill")||fb);   // behind the mound, the lantern and Karu

// ---------- where is everyone ----------
const AV={};   // name -> {el, tag, x (current spot, px), goal: "home"|"work"|"friend"|"out", walking, t (timer)}
let G=null;   // geometry: {u (Karu's width px), gy (road y), x0, x1 (road ends), spot: {home: x, work: x, friend: x}}
let people=[],homeLL=null;
const still=()=>document.body.classList.contains("fx-off")||matchMedia("(prefers-reduced-motion: reduce)").matches;
const asleep=()=>document.hidden||!!document.querySelector("#sleep.on");
function placeOf(p){
 if(p.home)return"home";const s=String(p.state||"").toLowerCase();
 if(/work|office|job|school|uni/.test(s))return"work";
 if(/friend/.test(s))return"friend";
 return p.lat!=null||p.km!=null||(s&&s!=="unknown"&&s!=="not_home")?"out":null}
function kmFromHome(p){if(p.lat==null&&p.km!=null)return p.km<1?Math.round(p.km*1000/50)*50+" m":p.km.toFixed(p.km<10?1:0)+" km";
 if(!homeLL||p.lat==null)return"";const R=6371,r=Math.PI/180,a=(p.lat-homeLL.lat)*r,b=(p.lon-homeLL.lon)*r;
 const h=Math.sin(a/2)**2+Math.cos(p.lat*r)*Math.cos(homeLL.lat*r)*Math.sin(b/2)**2,km=2*R*Math.asin(Math.sqrt(h));
 return km<1?Math.round(km*1000/50)*50+" m":km.toFixed(km<10?1:0)+" km"}
function subText(p,g){if(g!=="out")return"";const s=String(p.state||"");
 return s&&s!=="not_home"&&s!=="unknown"?s.replace(/_/g," "):"out"+(kmFromHome(p)?" · "+kmFromHome(p):"")}

// ---------- layout ----------
function layout(){
 const cs=fp.style,fx=parseFloat(cs.getPropertyValue("--fx")),fy=parseFloat(cs.getPropertyValue("--fy")),kw=parseFloat(cs.getPropertyValue("--kw"));
 const W=fp.clientWidth,H=fp.clientHeight;
 if(!(kw>0)||!W){V.classList.add("off");G=null;return}
 const gy=Math.min(H-8,fy+kw*.2),pad=10;
 // Work goes left of the lantern; Home and Friends share the space right of the mound. Shrink to fit, hide if too tight.
 const L=[pad,fx-kw*.92],R=[fx+kw*.6,W-pad];
 const needL=B.work.w*kw,needR=(B.home.w+B.friend.w)*kw+kw*.06;
 const s=Math.min(1,(L[1]-L[0])/needL,(R[1]-R[0])/needR);
 if(s<.55){V.classList.add("off");G=null;return}
 V.classList.remove("off");
 const u=kw*s,spot={};
 const put=(k,cx)=>{const b=B[k],w=b.w*u,h=b.h*u,e=b.el.style;e.left=(cx-w/2).toFixed(1)+"px";e.top=(gy-h+u*.012).toFixed(1)+"px";e.width=w.toFixed(1)+"px";e.height=h.toFixed(1)+"px";
  spot[k]=cx-w/2+b.door*w};
 put("work",Math.max(L[0]+B.work.w*u/2,L[1]-B.work.w*u/2-u*.04));
 const hw=B.home.w*u,fw=B.friend.w*u,gap=Math.max(u*.06,(R[1]-R[0]-hw-fw)/3);
 put("home",R[0]+gap*.6+hw/2);put("friend",Math.min(R[1]-fw/2,R[0]+gap*.6+hw+gap+fw/2));
 road.style.top=(gy-u*.03).toFixed(1)+"px";road.style.height=(u*.05).toFixed(1)+"px";
 V.style.setProperty("--vfs",Math.max(11,Math.min(15,u*.03)).toFixed(1)+"px");
 G={u,gy,x0:pad+u*.08,x1:W-pad-u*.08,spot,fx,kw};
 for(const n in AV){const a=AV[n];sizeAv(a);if(!a.walking)setX(a,target(a),0)}
 sizeDog();if(D.x!=null&&!D.walking){D.x=null;D.el.classList.remove("left");dogTick()}
 if(typeof placeStation==="function")placeStation()}

// ---------- avatars ----------
function sizeAv(a){if(!G)return;const w=G.u*.13,h=G.u*.217;a.w=w;Object.assign(a.el.style,{width:w.toFixed(1)+"px",height:h.toFixed(1)+"px",top:(G.gy-h+G.u*.01).toFixed(1)+"px"})}
function target(a){   // where this person stands now; two people at one door stand side by side
 if(!G)return 0;if(a.goal==="out"){a.el.style.setProperty("--vk",0);return a.x??G.fx}
 const here=Object.values(AV).filter(b=>b.goal===a.goal).sort((p,q)=>p.i-q.i),k=here.indexOf(a),n=here.length;
 a.el.style.setProperty("--vk",G.u<420?k:0);   // small stage: no room for the tags side by side
 return G.spot[a.goal]+(k-(n-1)/2)*G.u*.17+(a.yard||0)}
function curX(a){const m=new DOMMatrixReadOnly(getComputedStyle(a.el).transform);return m.m41+a.w/2}
const seat=a=>a.el.classList.toggle("sit",a.goal==="home"&&!a.walking&&!a.yard);   // home and still: on the bench
function setX(a,x,ms){   // slide to x over ms (0: jump); calls a.done() when there
 const e=a.el;clearTimeout(a.t);
 if(a.walking){const cx=curX(a);e.style.transition="none";e.style.transform=`translateX(${(cx-a.w/2).toFixed(1)}px)`;void e.offsetWidth;a.x=cx}
 const from=a.x??x;a.x=x;
 if(!ms||Math.abs(x-from)<2){a.walking=false;e.classList.remove("walk");e.style.transition="none";e.style.transform=`translateX(${(x-a.w/2).toFixed(1)}px)`;seat(a);return}
 a.walking=true;e.classList.add("walk");seat(a);e.classList.toggle("left",x<from);
 e.style.transition=`transform ${ms}ms linear`;e.style.transform=`translateX(${(x-a.w/2).toFixed(1)}px)`;
 a.t=setTimeout(()=>{a.walking=false;e.classList.remove("walk");if(a.goal!=="out"&&!a.yard)e.classList.remove("left");seat(a);a.done&&a.done()},ms+30)}
const speed=()=>G.u*.32;   // px/s: a stroll, ~3 s past Karu
function roadX(near){   // a random spot on the road where it's not hidden behind Karu's mound (fx +- .8 kw);
 // given the current x, it usually stays on the same side, so a stroller crosses behind the mound only now and then
 let segs=[[G.x0,G.fx-G.kw*.82],[G.fx+G.kw*.82,G.x1]].filter(s=>s[1]-s[0]>G.u*.1);
 const mine=near==null?null:segs.find(s=>near>=s[0]-2&&near<=s[1]+2);if(mine&&Math.random()<.8)segs=[mine];
 const tot=segs.reduce((t,s)=>t+s[1]-s[0],0);let r=Math.random()*tot;for(const s of segs){if(r<=s[1]-s[0])return s[0]+r;r-=s[1]-s[0]}return G.x1}
function walkTo(a,x,then){if(!G)return;const d=Math.abs(x-(a.walking?curX(a):a.x??x));a.done=then;setX(a,x,still()?0:Math.max(400,d/(speed()*(a.pace||1))*1000))}
// idle life: out = stroll the road; at a building = now and then a few steps into the yard and back
function idle(a){clearTimeout(a.idleT);
 a.idleT=setTimeout(()=>{if(!G||a.walking||asleep()||still())return idle(a);
  if(a.goal==="out")walkTo(a,roadX(a.x),()=>idle(a));
  else{a.yard=(Math.random()<.5?-1:1)*G.u*(.05+.07*Math.random());walkTo(a,target(a),()=>{
   a.idleT=setTimeout(()=>{a.yard=0;walkTo(a,target(a),()=>idle(a))},2500+Math.random()*4000)})}},
  a.goal==="out"?2500+Math.random()*5000:25000+Math.random()*35000)}
function makeAv(name,i){
 const L=LOOK[(WHO[name]??i)%LOOK.length],el=document.createElement("div");el.className="vav";el.title=name;
 el.innerHTML=`<div class="vfig">${avatarSvg(L)}</div><div class="vtag"><i style="background:${L.top}"></i>${name.replace(/[&<>"]/g,"")}<span></span></div>`;
 el.onclick=()=>{const w=document.getElementById("who");if(w)w.click()};   // same as a tap on Who's home: the map
 V.appendChild(el);const a={el,tag:el.querySelector(".vtag span"),i,goal:null,x:null};sizeAv(a);return a}

// ---------- The dog: with someone home, he stays home at their side (running out to meet whoever is coming home)
// and now and then trots round the garden; with no one home, he wanders up and down the street, sniffing about.
// (The lying-down pose, .sleep, is drawn but not used for now.)
const D={el:document.createElement("div"),goal:"dog",pace:2.2,x:null,w:0,alone:false,roamUntil:0};
D.el.className="vav vdog";D.el.title=DOGNAME;
D.el.innerHTML=`<div class="vfig">${DOG}</div><div class="vtag"><i style="background:${COAT}"></i>${DOGNAME.replace(/[&<>"]/g,"")}</div>`;if(!DOGNAME)D.el.style.display="none";   // no dog in config.json
D.el.onclick=()=>excite(3000);   // a pat: happy hops
V.insertBefore(D.el,V.querySelector(".vb-friend").nextSibling);   // in front of the houses, behind the people
function sizeDog(){if(!G)return;const w=G.u*.17,h=w*64/92;D.w=w;Object.assign(D.el.style,{width:w.toFixed(1)+"px",height:h.toFixed(1)+"px",top:(G.gy-h+G.u*.012).toFixed(1)+"px"})}
function excite(ms){D.el.classList.add("excited");clearTimeout(D.exT);D.exT=setTimeout(()=>D.el.classList.remove("excited"),ms)}
const xOf=a=>a.walking?curX(a):a.x;
function dogTick(){
 if(!G||asleep())return;
 const home=Object.values(AV).filter(a=>a.goal==="home"&&a.x!=null),lo=G.fx+G.kw*.78,hi=G.x1;   // home patch: right of Karu's mound
 const clampX=x=>Math.max(lo,Math.min(hi,x));
 if(D.x==null){setX(D,clampX(G.spot.home+G.u*.16),0)}
 if(!home.length){   // no one home: wander the street at a trot, a sniff at each stop
  D.alone=true;D.pace=1.3;
  if(still()){setX(D,clampX(G.spot.home+G.u*.16),0);return}   // Effects: Off -- no teleporting about: he waits by the door
  if(!D.walking&&Date.now()>=D.roamUntil){D.roamUntil=Date.now()+1e9;
   walkTo(D,roadX(D.x),()=>{D.roamUntil=Date.now()+3000+Math.random()*6000})}
  return}
 D.pace=2.2;
 if(D.alone){D.alone=false;D.roamUntil=0;excite(6000)}   // someone's home: run to them, wagging
 if(Date.now()<D.roamUntil)return;
 const xs=home.map(xOf),right=Math.max(...xs),person=home[xs.indexOf(right)];
 if(!still()&&!home.some(a=>a.walking)&&Math.random()<.07){   // off round the garden for a bit
  D.roamUntil=Date.now()+6000+Math.random()*5000;D.pace=1.3;walkTo(D,clampX(G.spot.home+G.u*(Math.random()*.5-.25)),()=>{});return}
 const want=clampX(right+G.u*.13);
 if(Math.abs(D.x-want)>G.u*.05||(D.walking&&person.walking))walkTo(D,want,()=>D.el.classList.toggle("left",xOf(person)<D.x));
 else if(!D.walking)D.el.classList.toggle("left",xOf(person)<D.x)}
setInterval(dogTick,1500);

function update(j){
 if(!j||!Array.isArray(j.people))return;
 homeLL=j.home||null;people=j.people;
 if(!G)layout();
 const names=people.map(p=>p.name).sort();
 for(const n in AV)if(!names.includes(n)){clearTimeout(AV[n].t);clearTimeout(AV[n].idleT);AV[n].el.remove();delete AV[n]}
 const moved=[];
 for(const p of people){
  const g=placeOf(p);let a=AV[p.name];
  if(!a)a=AV[p.name]=makeAv(p.name,names.indexOf(p.name));
  a.el.style.display=g?"":"none";a.tag.textContent=subText(p,g);
  if(g!==a.goal){const first=a.goal===null;a.goal=g;a.yard=0;moved.push([a,first])}}
 for(const k in B)B[k].el.classList.toggle("occ",Object.values(AV).some(a=>a.goal===k));
 if(!G)return;
 setTimeout(dogTick,300);
 // everyone (re)aims after the moves, so pairs at one door re-space themselves
 for(const n in AV){const a=AV[n],m=moved.find(x=>x[0]===a);if(!a.goal)continue;
  if(m&&m[1]){a.x=a.goal==="out"?roadX():target(a);setX(a,a.x,0);idle(a)}   // first sight: just be there
  else if(m){const x=a.goal==="out"?roadX():target(a);walkTo(a,x,()=>idle(a))}   // leaving: walk out onto the road
  else if(!a.walking&&a.goal!=="out"&&Math.abs(target(a)-a.x)>2)walkTo(a,target(a),()=>idle(a))}}

// ---------- the weather station: a small floating "22.8°" by the house's roof; a tap opens all its readings ----------
// Data: /dash/station (dashdata.station: Home Assistant's sensor.weather_station_*), every 60 s while awake.
// Hidden when the station or Home Assistant is off. The card closes on a tap outside, Escape, or after 40 s.
const SCSS=`
#vstation{position:absolute;pointer-events:auto;cursor:pointer;z-index:4;white-space:nowrap;font:700 var(--vfs,14px)/1 system-ui,sans-serif;
 color:#f4f6fb;padding:4px 9px 5px 7px;border-radius:999px;background:rgba(10,14,26,.62);border:1px solid rgba(255,255,255,.18);
 -webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);box-shadow:0 4px 12px rgba(0,0,0,.25);animation:vsfloat 4.5s ease-in-out infinite;translate:-50% -100%}
#vstation svg{width:.9em;height:1.05em;vertical-align:-.17em;margin-right:.3em}
#vstation.hide,.voff{display:none!important}
@keyframes vsfloat{50%{transform:translateY(-4px)}}
#vscard{position:absolute;pointer-events:auto;z-index:5;width:min(300px,86vw);padding:14px 16px 12px;border-radius:18px;color:#f4f6fb;
 font:500 14px/1.3 system-ui,sans-serif;background:rgba(10,14,26,.78);border:1px solid rgba(255,255,255,.16);-webkit-backdrop-filter:blur(14px);
 backdrop-filter:blur(14px);box-shadow:0 12px 32px rgba(0,0,0,.4);translate:0 calc(-100% - 10px);transition:opacity .2s}
#vscard[hidden]{display:none}
#vscard .vh{display:flex;justify-content:space-between;align-items:baseline;gap:8px;font-size:12px;color:#aab3c5}
#vscard .vt{font-size:40px;font-weight:800;letter-spacing:-.02em;margin:4px 0 0;color:#fff}
#vscard .vt small{font-size:14px;font-weight:600;color:#aab3c5;margin-left:8px;letter-spacing:0}
#vscard .vspark{width:100%;height:46px;display:block;margin:6px 0 2px}
#vscard .vg{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px}
#vscard .vg div{background:rgba(255,255,255,.07);border-radius:12px;padding:7px 10px}
#vscard .vg b{display:block;font-size:17px;color:#fff}#vscard .vg span{font-size:11.5px;color:#aab3c5}
#vscard .vstale{color:#ffb38a}
@media(prefers-reduced-motion:reduce){#vstation{animation:none}}`;
const sst=document.createElement("style");sst.textContent=SCSS;document.head.appendChild(sst);
const TH=`<svg viewBox="0 0 12 22" aria-hidden="true"><path d="M4 13.5V4a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0z" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="6" cy="16.6" r="2.2" fill="#ff8a6b"/><path d="M6 15V8" stroke="#ff8a6b" stroke-width="1.8" stroke-linecap="round"/></svg>`;
const SB=document.createElement("div");SB.id="vstation";SB.className="hide";SB.setAttribute("role","button");SB.title="Weather station";
const SC=document.createElement("div");SC.id="vscard";SC.hidden=true;
fp.append(SB,SC);   // on the stage, not in #village: Karu's box (z-index 2) lies over the village and takes its taps
let ST=null,scT=0;
const f1=v=>v==null?"–":(Math.round(v*10)/10).toFixed(1);
function ago(iso){const m=Math.round((Date.now()-Date.parse(iso))/60000);return !(m>=0)?"":m<2?"just now":m<60?m+" min ago":m<1440?Math.round(m/60)+" h ago":"a while ago"}
function spark(pts){if(!pts||pts.length<2)return"";
 const W=268,H=46,t0=pts[0][0],t1=pts[pts.length-1][0],vs=pts.map(p=>p[1]),lo=Math.min(...vs),hi=Math.max(...vs),r=Math.max(hi-lo,1);
 const xy=pts.map(p=>[(p[0]-t0)/Math.max(t1-t0,1)*(W-8)+4,H-6-(p[1]-lo)/r*(H-14)]),d=xy.map((q,i)=>(i?"L":"M")+q[0].toFixed(1)+" "+q[1].toFixed(1)).join("");
 const e=xy[xy.length-1];
 return `<svg class="vspark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"><path d="${d}L${e[0].toFixed(1)} ${H}L4 ${H}z" fill="rgba(255,154,107,.16)"/>
  <path d="${d}" fill="none" stroke="#ff9a6b" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/><circle cx="${e[0].toFixed(1)}" cy="${e[1].toFixed(1)}" r="3.2" fill="#ff9a6b"/></svg>`}
function card(){const s=ST;if(!s)return;
 const stale=s.seen&&Date.now()-Date.parse(s.seen)>30*60000,hrs=s.temps.length>1?Math.round((s.temps[s.temps.length-1][0]-s.temps[0][0])/3600):0;
 const tr={rising:" ↑",falling:" ↓",steady:" →"}[s.trend]||"";
 SC.innerHTML=`<div class="vh"><span>Home weather station</span><span class="${stale?"vstale":""}">${stale?"no news since ":""}${ago(s.seen)}</span></div>
  <div class="vt">${f1(s.temp)}°<small>${s.lo!=null?"low "+f1(s.lo)+"° · high "+f1(s.hi)+"°":""}</small></div>
  ${spark(s.temps)}<div class="vh"><span>${hrs>=1?"last "+(hrs>=23?"24":hrs)+" h":""}</span><span>${s.temp2!=null?"2nd sensor "+f1(s.temp2)+"°":""}</span></div>
  <div class="vg"><div><b>${s.humidity!=null?Math.round(s.humidity)+"%":"–"}</b><span>Humidity</span></div>
  <div><b>${s.pressure!=null?Math.round(s.pressure)+tr:"–"}</b><span>Pressure, hPa${s.trend?" · "+s.trend:""}</span></div>
  <div><b>${s.rain!=null?Math.round(s.rain)+"%":"–"}</b><span>Rain sensor</span></div>
  <div><b>${s.light!=null?Math.round(s.light)+"%":"–"}</b><span>Light</span></div></div>`}
function placeStation(){const off=!G||V.classList.contains("off");SB.classList.toggle("voff",off);SC.classList.toggle("voff",off);if(off)return;SB.style.fontSize=V.style.getPropertyValue("--vfs");const e=B.home.el,l=parseFloat(e.style.left),t=parseFloat(e.style.top),w=parseFloat(e.style.width);
 SB.style.left=(l+w*.2).toFixed(1)+"px";SB.style.top=(t+w*.12).toFixed(1)+"px";   // over the left slope of the roof, clear of the chimney
 const cw=Math.min(300,innerWidth*.86),x=Math.max(8,Math.min(fp.clientWidth-cw-8,l+w*.2-30));   // opens to the right, away from Karu
 SC.style.left=x.toFixed(1)+"px";SC.style.top=(t+w*.12-SB.offsetHeight-2).toFixed(1)+"px"}
function closeCard(){SC.hidden=true;clearTimeout(scT)}
for(const el of[SB,SC])el.addEventListener("pointerdown",e=>e.stopPropagation());   // not a poke at Karu
SB.addEventListener("click",e=>{e.stopPropagation();if(!SC.hidden)return closeCard();card();SC.hidden=false;placeStation();clearTimeout(scT);scT=setTimeout(closeCard,40000);loadStation()});
SC.addEventListener("click",e=>e.stopPropagation());
document.addEventListener("click",e=>{if(!SC.hidden&&!SC.contains(e.target)&&e.target!==SB)closeCard()},true);
addEventListener("keydown",e=>{if(e.key==="Escape")closeCard()});
async function loadStation(){if(asleep()&&SC.hidden)return;
 try{const t=typeof tok==="function"?tok():"",r=await fetch("/dash/station",{headers:{"X-Token":t||""}});if(!r.ok)return;ST=await r.json()}catch(e){return}
 SB.classList.toggle("hide",!ST.ok);if(!ST.ok)return closeCard();
 SB.innerHTML=TH+f1(ST.temp)+"°";SB.title="Weather station · "+f1(ST.temp)+"°, humidity "+Math.round(ST.humidity??0)+"%";
 if(!SC.hidden)card();placeStation()}
loadStation();setInterval(loadStation,60000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)loadStation()});

addEventListener("dash-people",e=>update(e.detail));
let lt=0;const soon=()=>{clearTimeout(lt);lt=setTimeout(layout,160)};
addEventListener("resize",soon);
new MutationObserver(soon).observe(fp,{attributes:true,attributeFilter:["style"]});   // karustage.js moved Karu
new MutationObserver(soon).observe(document.body,{attributes:true,attributeFilter:["class"]});   // overlays open/close
layout();
window.Village={update,layout};
})();
