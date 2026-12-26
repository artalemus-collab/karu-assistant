// Karu, the dashboard's bear: slate blue, a mustard scarf, a sprig behind one ear (replaces the drawn-in-code fox in dash.html).
// The SVG is built once and stays in #foxbox. dash.html's tick() only says which state he is in (Karu.frame):
//   sleep | wait | listen | think | speak | impatient | excited | dance
// and a small engine here poses him every animation frame: each body part (head, mouth, arm, scarf, tail, legs, eyes, lids)
// gets an SVG transform from a procedural pose for the state, plus one-shot gestures on top (glance, yawn, hop,
// sneeze, groom, spin, ...), all eased toward so states blend instead of snapping.
// Dancing follows the music: the player's <audio> is tapped with captureStream() (it keeps playing normally) and a
// small beat tracker (onset flux -> autocorrelation tempo -> phase-locked beat clock) drives the moves. Speech works
// the same way on Piper's audio (window.piperAudio, voice.js), so the mouth moves with the real voice.
// Same 200x240 box as the fox, feet at y=234, so the shadow/glow staging in dashx.js lines up unchanged.
(()=>{
const F="#7189ad",FS="#566d92",FL="#93a8c6",MZ="#f1e6d2",N="#2a2733",K="#1f1a17",SCF="#dfa23a",SD="#b87a22",IN="#d99a94",LF="#7fae6b",LFD="#55824a",PAW="#4b5f82";
const SVG=`<svg class="karu" viewBox="0 0 200 240" xmlns="http://www.w3.org/2000/svg" aria-label="Karu the bear">
<defs><clipPath id="karuPup"><ellipse cx="67" cy="78" rx="5" ry="6.3"/><ellipse cx="100" cy="79" rx="5" ry="6.3"/></clipPath></defs>
<g class="k-root">
 <g class="k-tail"><ellipse cx="156" cy="184" rx="12" ry="10.5" fill="${FL}" class="o"/></g>
 <g class="k-legL"><path d="M72 192Q68 218 66 224Q62 234 76 234L94 234Q103 234 102 224L102 196Z" fill="${F}" class="o"/>
  <path d="M74 233Q75 224 84 224Q93 224 94 233" fill="${PAW}" opacity=".5"/></g>
 <g class="k-legR"><g class="k-footR"><path d="M108 196L108 224Q107 234 116 234L136 234Q149 234 145 224Q142 214 141 192Z" fill="${F}" class="o"/>
  <path d="M117 233Q118 224 127 224Q136 224 137 233" fill="${PAW}" opacity=".5"/></g></g>
 <g class="k-body">
  <path d="M72 112C54 138 50 174 62 196C72 212 140 212 150 194C160 172 154 136 132 112Z" fill="${F}" class="o"/>
  <path d="M149 194C158 172 152 138 131 114L122 114C140 146 143 178 132 205Q145 202 149 194Z" fill="${FS}" opacity=".55"/>
  <path d="M74 138C61 156 61 184 72 196C82 205 104 205 111 194C119 178 116 154 104 138Z" fill="${MZ}" opacity=".95"/>
  <path d="M66 128C48 138 41 158 43 176C45 187 58 187 60 176C62 166 66 158 72 150Z" fill="${F}"/><path d="M66 128C48 138 41 158 43 176C45 187 58 187 60 176C61.5 168 64 162 67 157" fill="none" class="o"/>
  <g class="k-wing"><path d="M122 128C144 132 158 152 162 174C164 187 150 191 145 181C140 170 133 163 122 158Z" fill="${F}"/><path d="M130 131C146 138 159 154 162 174C164 187 150 191 145 181C141 172 135 166 127 161" fill="none" class="o"/>
   <path d="M151 181L149 176M157 179L155 174" stroke="${K}" stroke-width="1.8" stroke-linecap="round"/></g>
  <g class="k-barrel"><path d="M57 178L55.5 169L80.5 171L79 180L73.5 173.5L68 180L62.5 172.5Z" fill="${SCF}" class="o"/><path d="M58 124L81 126L80 172L55.5 170Z" fill="${SCF}" class="o"/>
   <path d="M58.3 146L79.2 147.8M57.6 156L79 157.8" stroke="${MZ}" stroke-width="3.4"/></g>
  <path d="M54 108Q98 126 138 105Q149 118 141 130Q98 150 58 133Q47 121 54 108Z" fill="${SCF}" class="o"/>
  <path d="M62 125Q99 139 137 121" stroke="${SD}" stroke-width="2.4" fill="none" stroke-linecap="round"/>
 </g>
 <g class="k-head">
  <g class="k-ears"><circle cx="54" cy="44" r="15" fill="${F}" class="o"/><circle cx="55" cy="45" r="7.5" fill="${IN}"/>
   <circle cx="121" cy="45" r="15" fill="${F}" class="o"/><circle cx="120" cy="46" r="7.5" fill="${IN}"/></g>
  <path d="M44 78C42 48 64 34 88 34C113 34 134 50 132 80C130 106 112 118 87 118C62 118 46 104 44 78Z" fill="${F}" class="o"/>
  <path d="M122 54C132 72 128 100 106 113C124 110 131 98 132 80C132.6 70 129 60 122 54Z" fill="${FS}" opacity=".5"/>
  <path d="M66 42Q78 37 92 38" stroke="${FL}" stroke-width="4" fill="none" stroke-linecap="round"/>
  <g class="k-leaf"><path d="M104 40Q110 32 112 22" stroke="${K}" stroke-width="5.4" fill="none" stroke-linecap="round"/><path d="M104 40Q110 32 112 22" stroke="${LFD}" stroke-width="2.6" fill="none" stroke-linecap="round"/>
   <path d="M112 24C108 10 118 2 130 2C132 14 126 24 112 24Z" fill="${LF}" class="o"/><path d="M109 31C98 30 92 22 92 13C103 13 111 19 109 31Z" fill="${LF}" class="o"/>
   <path d="M114 21Q120 13 127 6M107 28Q101 22 96 17" stroke="${LFD}" stroke-width="1.8" fill="none" stroke-linecap="round"/></g>
  <ellipse class="k-blush" cx="113" cy="92" rx="8" ry="4.4" fill="#ff8fa3"/><ellipse class="k-blush" cx="54" cy="91" rx="6.5" ry="4.2" fill="#ff8fa3"/>
  <g class="k-eo"><g class="k-pupils">
   <ellipse cx="67" cy="78" rx="5" ry="6.3" fill="${K}"/><ellipse cx="100" cy="79" rx="5" ry="6.3" fill="${K}"/>
   <circle cx="68.8" cy="75.5" r="1.9" fill="#fff"/><circle cx="101.8" cy="76.5" r="1.9" fill="#fff"/>
   <g class="k-lid" clip-path="url(#karuPup)" fill="${F}"><rect class="k-lidL" x="58" y="57.5" width="18" height="14"/><rect class="k-lidR" x="91" y="58.5" width="18" height="14"/></g></g></g>
  <g class="k-ec" stroke="${K}" stroke-width="3" fill="none" stroke-linecap="round"><path d="M61 79Q67 84 73 79M94 80Q100 85 106 80"/></g>
  <g class="k-eh" stroke="${K}" stroke-width="3.2" fill="none" stroke-linecap="round"><path d="M61 81Q67 73 73 81M94 82Q100 74 106 82"/></g>
  <path class="k-jaw o" d="M69 99Q82 104 95 99Q96 112 82 113Q68 112 69 99Z" fill="${MZ}"/>
  <path class="k-mouth" d="M72 101Q82 105 92 101Q92 111 82 111.5Q72 111 72 101Z" fill="#7a2b2b"/>
  <path d="M82 84C96 84 104 91 103 98C102 105 92 107 82 104C72 107 62 105 61 98C60 91 68 84 82 84Z" fill="${MZ}" class="o"/>
  <path d="M74 86Q82 82 90 86Q90 94 82 95Q74 94 74 86Z" fill="${N}"/>
  <path d="M77 87.5Q80 85.8 83 86.4" stroke="#fff" stroke-width="1.6" fill="none" stroke-linecap="round" opacity=".7"/>
  <path d="M82 95V99M75 100Q79 102 82 99Q85 102 89 100" stroke="${K}" stroke-width="2" fill="none" stroke-linecap="round"/>
 </g>
</g>
<g class="k-x" font-weight="700">
 <g class="k-z" fill="#9db4ff"><text x="140" y="44" font-size="22">z</text><text x="156" y="28" font-size="28">Z</text><text x="172" y="12" font-size="18">z</text></g>
 <text class="k-bang" x="146" y="48" font-size="40" fill="#ffd166">!</text>
 <text class="k-dots" x="140" y="48" font-size="34" fill="#ffd166">…</text>
 <text class="k-q" x="136" y="40" font-size="36" fill="#9be7ff">?</text>
 <path class="k-sweat" d="M136 50Q143 60 140 65Q136 69 132 65Q129 60 136 50Z" fill="#8fdbe0" stroke="${K}" stroke-width="2.2" stroke-linejoin="round"/>
 <g class="k-spark" fill="#ffd166"><text x="14" y="44" font-size="26">✦</text><text x="160" y="62" font-size="22">✦</text><text x="20" y="150" font-size="18">✦</text></g>
 <g class="k-notes"><text x="150" y="64" font-size="28" fill="#c4b5fd">♪</text><text x="8" y="70" font-size="26" fill="#7dd3fc">♫</text><text x="166" y="112" font-size="22" fill="#f9a8d4">♪</text></g>
 <g class="k-heart" fill="#ff6b8b"><text x="132" y="44" font-size="28">♥</text><text x="154" y="76" font-size="18">♥</text><text x="18" y="56" font-size="20">♥</text></g>
</g></svg>`;

const CSS=`
svg.karu{overflow:visible}
.karu .o{stroke:#1f1a17;stroke-width:2.6;stroke-linejoin:round;stroke-linecap:round}
.karu .o-thin{stroke-width:1.6}
.karu .k-x text{stroke:#1f1a17;stroke-width:3;stroke-linejoin:round;paint-order:stroke}
.karu .k-mouth,.karu .k-blush{opacity:0}
.karu .k-ec,.karu .k-eh,.karu .k-x>*{display:none}
.karu[data-e=closed] .k-eo,.karu[data-e=happy] .k-eo{display:none}
.karu[data-e=closed] .k-ec,.karu[data-e=happy] .k-eh{display:inline}
.karu[data-fx~=z] .k-z,.karu[data-fx~=bang] .k-bang,.karu[data-fx~=dots] .k-dots,.karu[data-fx~=q] .k-q,.karu[data-fx~=sweat] .k-sweat,
.karu[data-fx~=spark] .k-spark,.karu[data-fx~=notes] .k-notes,.karu[data-fx~=heart] .k-heart{display:inline}
.karu .k-z text{animation:k-float 3.6s ease-in infinite;opacity:0}
.karu .k-z text:nth-child(2){animation-delay:1.2s}
.karu .k-z text:nth-child(3){animation-delay:2.4s}
.karu .k-spark text{transform-box:fill-box;transform-origin:center;animation:k-twinkle .7s ease-in-out infinite alternate}
.karu .k-spark text:nth-child(2){animation-delay:.35s}
.karu .k-notes text,.karu .k-heart text{transform-box:fill-box;transform-origin:center;opacity:0;animation:k-note var(--knote,2.4s) ease-out infinite}
.karu .k-notes text:nth-child(2),.karu .k-heart text:nth-child(2){animation-delay:calc(var(--knote,2.4s)/3)}
.karu .k-notes text:nth-child(3),.karu .k-heart text:nth-child(3){animation-delay:calc(var(--knote,2.4s)*2/3)}
.karu .k-heart text{animation-duration:1.6s}
.karu .k-q{transform-box:fill-box;transform-origin:50% 100%;animation:k-pop .35s cubic-bezier(.3,1.6,.5,1)}
.karu .k-bang{transform-box:fill-box;transform-origin:50% 100%;animation:k-pop .3s cubic-bezier(.3,1.6,.5,1)}
.karu .k-sweat{animation:k-drip 1.4s ease-in infinite}
@keyframes k-float{0%{opacity:0;transform:translate(0,6px)}20%{opacity:1}100%{opacity:0;transform:translate(10px,-16px)}}
@keyframes k-twinkle{from{transform:scale(.6) rotate(0);opacity:.6}to{transform:scale(1.15) rotate(25deg);opacity:1}}
@keyframes k-note{0%{opacity:0;transform:translate(0,10px) rotate(-12deg) scale(.7)}15%{opacity:1}100%{opacity:0;transform:translate(-10px,-40px) rotate(16deg) scale(1.1)}}
@keyframes k-pop{from{transform:scale(.2)}to{transform:scale(1)}}
@keyframes k-drip{0%{opacity:0;transform:translate(0,-4px)}25%{opacity:1}100%{opacity:0;transform:translate(1px,10px)}}
@media (prefers-reduced-motion:reduce){.karu *{animation:none!important}}
`;
const st=document.createElement("style");st.id="karu-css";st.textContent=CSS;document.head.appendChild(st);

// ---------- small maths ----------
const PI=Math.PI,TAU=2*PI,sin=Math.sin,cos=Math.cos,ab=Math.abs,mx=Math.max,mn=Math.min,ex=Math.exp,rnd=Math.random;
const cl=(v,a=0,b=1)=>v<a?a:v>b?b:v;
const ease=u=>u<.5?2*u*u:1-2*(1-u)*(1-u);
const env=(u,a=.2,b=.25)=>{const v=cl(mn(u/a,(1-u)/b));return v*v*(3-2*v)};   // fade in over a, out over b (of the gesture)
const nz=(t,s)=>.5*sin(t+s)+.3*sin(t*2.13+s*1.7)+.2*sin(t*.37+s*3.1);       // smooth wander, about -1..1
const pick=w=>{let s=0;for(const k in w)s+=w[k];let r=rnd()*s;for(const k in w)if((r-=w[k])<0)return k;return Object.keys(w)[0]};
// a hop over u = 0..1: crouch, fly (stretched), land (squashed); h = height in drawing units
function hop(u,h){if(u<.2){const k=sin(u/.2*PI);return{y:2.5*k,q:.07*k}}
 if(u<.78){const v=(u-.2)/.58;return{y:-h*4*v*(1-v),q:-.05*sin(v*PI)}}
 const k=sin((u-.78)/.22*PI);return{y:1.8*k,q:.08*k}}
const squash=(p,q)=>{p.sy*=1-q;p.sx*=1+q*.7};

// ---------- audio taps (captureStream, so the element itself still plays normally) ----------
let AC=null,acTry=0;
function ctx(){if(AC===null){try{AC=new (window.AudioContext||window.webkitAudioContext)()}catch(e){AC=false}}
 if(AC&&AC.state==="suspended"&&performance.now()-acTry>3000){acTry=performance.now();AC.resume().catch(()=>{})}   // needs a past tap (the Start button)
 return AC&&AC.state==="running"?AC:null}
const streams=new WeakMap();
function tap(fft){return{el:null,trk:"",an:null,src:null,
 attach(m){const C=ctx();if(!C||!m||typeof m.captureStream!=="function")return false;   // never mozCaptureStream: Firefox's mutes the element
  let s=streams.get(m);if(!s){try{s=m.captureStream()}catch(e){return false}streams.set(m,s)}
  const tr=s.getAudioTracks()[0];if(!tr)return false;   // nothing loaded yet
  if(this.el===m&&this.trk===tr.id)return true;
  try{if(this.src)this.src.disconnect()}catch(e){}
  if(!this.an){this.an=C.createAnalyser();this.an.fftSize=fft;this.an.smoothingTimeConstant=0;
   const g=C.createGain();g.gain.value=0;this.an.connect(g);g.connect(C.destination);   // silent sink keeps the analyser pulling
   this.f=new Uint8Array(this.an.frequencyBinCount);this.w=new Uint8Array(fft)}
  try{this.src=C.createMediaStreamSource(new MediaStream([tr]));this.src.connect(this.an)}catch(e){this.src=null;return false}
  this.el=m;this.trk=tr.id;return true}}}
const mtap=tap(1024),vtap=tap(512);

// ---------- the beat: tempo by autocorrelation of an onset envelope, phase nudged by each onset ----------
const BT={P:60/116,t0:0,level:0,ls:0,live:false,quiet:0,odf:[],tm:[],prev:new Uint8Array(64),peak:.05,lastOn:0,acAt:0,attAt:0,pend:0,timer:0};
const nowS=()=>performance.now()/1000;
function setPeriod(p){const t=nowS(),b=(t-BT.t0)/BT.P;let np=BT.P;
 if(ab(p/BT.P-1)<.06)np=BT.P*.7+p*.3;                   // small drift: follow
 else if(BT.pend&&ab(BT.pend/p-1)<.04){np=p;BT.pend=0}   // a jump: only after two estimates agree
 else BT.pend=p;
 BT.P=np;BT.t0=t-b*np}
function tempo(){const x=BT.odf,n=x.length;if(n<180)return;
 const dt=(BT.tm[n-1]-BT.tm[0])/(n-1);if(!(dt>0))return;
 let m=0;for(const v of x)m+=v;m/=n;const y=x.map(v=>v-m);
 let r0=0;for(const v of y)r0+=v*v;if(r0<=0)return;
 const lo=mx(2,Math.floor(60/180/dt)),hi=Math.ceil(60/70/dt),r=[];
 const rr=L=>{if(r[L]!==undefined)return r[L];let s=0;for(let i=L;i<n;i++)s+=y[i]*y[i-L];return r[L]=s/(n-L)*n/r0};
 let best=-1e9,bl=0;
 for(let L=lo;L<=hi;L++){const bpm=60/(L*dt),w=ex(-.5*Math.pow(Math.log2(bpm/118)/.75,2));
  const s=(rr(L)+.5*(2*L<n?rr(2*L):0))*w;   // a real beat also lines up two beats later
  if(s>best){best=s;bl=L}}
 if(rr(bl)<.08)return;   // no clear pulse (speech, ambient): keep the old tempo
 const a=rr(bl-1),b=rr(bl),c=rr(bl+1),den=a-2*b+c,Lf=bl+(den<0?cl(.5*(a-c)/den,-.5,.5):0);
 setPeriod(Lf*dt)}
function sample(){
 const au=window.DASH&&window.DASH.audio,t=nowS();
 if(au&&t-BT.attAt>1){BT.attAt=t;mtap.attach(au)}   // also picks up the new track after a src change
 if(!mtap.an||mtap.el!==au||!au||au.paused){BT.live=false;return}
 mtap.an.getByteFrequencyData(mtap.f);
 let fl=0,en=0;const f=mtap.f,pv=BT.prev;
 for(let i=1;i<48;i++){const v=f[i],d=v-pv[i];if(d>0)fl+=i<8?d*2:d;en+=v;pv[i]=v}   // ~40 Hz-2 kHz, the kick counts double
 const lv=en/(47*255);
 if(lv<.03){if(!BT.quiet)BT.quiet=t}else BT.quiet=0;
 BT.live=!(BT.quiet&&t-BT.quiet>1.5);
 BT.ls+=(lv-BT.ls)*.04;BT.peak=mx(BT.ls,BT.peak*.9997);   // loudness against the song's own loud parts
 BT.level+=(cl((BT.ls/BT.peak-.55)/.4)-BT.level)*.03;
 const x=BT.odf,tm=BT.tm;x.push(fl);tm.push(t);if(x.length>320){x.shift();tm.shift()}
 const n=x.length;
 if(n>60){let s=0,s2=0;for(let i=n-50;i<n;i++){s+=x[i];s2+=x[i]*x[i]}const mu=s/50,sd=Math.sqrt(mx(0,s2/50-mu*mu));
  const v=x[n-2],to=tm[n-2];
  if(v>mu+1.4*sd&&v>x[n-3]&&v>=x[n-1]&&to-BT.lastOn>.22*BT.P){BT.lastOn=to;
   const b=(to-BT.t0)/BT.P,err=b-Math.round(b);
   if(ab(err)<.3)BT.t0+=err*BT.P*(v>mu+2.5*sd?.2:.1)}}
 if(t-BT.acAt>1){BT.acAt=t;tempo()}}
function beatRun(on){if(on&&!BT.timer){BT.timer=setInterval(sample,20);BT.attAt=0}else if(!on&&BT.timer){clearInterval(BT.timer);BT.timer=0;BT.live=false}}
// lead: draw slightly ahead to cover frame + easing delay, minus the speakers' own latency (bigger on Bluetooth)
function beat(){const lead=cl(.07-(AC&&AC.outputLatency||.03),-.3,.1),b=(nowS()+lead-BT.t0)/BT.P;return{b,ph:b-Math.floor(b),n:Math.floor(b),level:BT.live?BT.level:.62,live:BT.live}}

// ---------- gestures: one-shot moves layered on the state's pose; f(pose, u 0..1, t, g) ----------
const G={
 glance:{d:1.7,f(p,u,t,g){const e=env(u,.12,.25)*g.dir;p.gx+=3.2*e;p.hx+=1.8*e;p.head+=1.6*e}},
 lookUp:{d:2,f(p,u){const e=env(u,.25,.3);p.gy-=2.4*e;p.head+=7*e;p.gx-=1*e}},
 curious:{d:2.4,f(p,u){const e=env(u,.2,.25);p.head+=9*e;p.hx-=2*e;p.wide+=.7*e;p.gy-=1*e;if(u>.15&&u<.85)p.fx.push("q")}},
 hop:{d:.9,f(p,u){const h=hop(u,14);p.y+=h.y;squash(p,h.q);p.wing-=28*sin(u*PI);p.legL+=mx(0,-h.y)*.25;p.legR+=mx(0,-h.y)*.25}},
 yawn:{d:2.8,f(p,u){const e=env(u,.3,.3);p.jaw=mx(p.jaw,1.05*e);if(e>.35)p.eye="closed";p.head+=8*e;p.wing-=45*e;p.sy*=1+.04*e;p.body-=2*e;
  if(u>.82)p.rot+=1.5*sin(u*90)*(1-u)*5}},
 flap:{d:1.1,f(p,u,t){const e=env(u,.1,.2);p.wing+=(-12-36*(.5+.5*sin(u*TAU*3.5)))*e;p.y-=3*e;p.tail+=10*sin(t*30)*e}},
 groom:{d:2.2,f(p,u,t){const e=env(u,.25,.25);p.head-=13*e;p.hy+=5*e;p.hx-=2*e;if(e>.5){p.eye="closed";p.jaw=mx(p.jaw,.3*ab(sin(t*18)))}}},
 shake:{d:.9,f(p,u){const e=env(u,.1,.2),w=u*TAU*6;p.rot+=4*sin(w)*e;p.body+=3*sin(w+1)*e;p.head+=6*sin(w+2)*e;p.tail+=20*sin(w*1.2)*e;p.y-=2*e;if(e>.3)p.eye="closed"}},
 tap:{d:1.8,f(p,u){const e=env(u,.1,.15);p.foot+=16*mx(0,sin(u*TAU*4))*e;p.gy+=1.5*e;p.head-=2*e}},
 peek:{d:2,f(p,u){const e=env(u,.2,.25);p.gx+=3.5*e;p.gy+=2*e;p.hx+=3*e;p.head-=3*e}},
 content:{d:1.9,f(p,u){const e=env(u,.2,.25);if(e>.3)p.eye="happy";p.blush=mx(p.blush,.8*e);p.head+=3*sin(u*TAU*2)*e;p.tail+=12*sin(u*TAU*4)*e}},
 sneeze:{d:1.5,f(p,u){if(u<.55){const e=ease(u/.55);p.head+=9*e;p.jaw=mx(p.jaw,.4*e);if(e>.5)p.eye="closed";p.sy*=1+.03*e;p.wide+=.4*(1-e)}
  else{const v=(u-.55)/.45,a=v<.12?v/.12:ex(-(v-.12)*5);p.head+=9*(1-a)*(1-v)-12*a;p.jaw=mx(p.jaw,.95*a);p.rot-=3*a;p.y+=2*a;p.eye="closed";if(v<.5)p.fx.push("bang")}}},
 shuffle:{d:1.3,f(p,u,t,g){E.home=g.from+(g.to-g.from)*ease(u);const w=sin(u*TAU*2);p.legL+=5*mx(0,w);p.legR+=5*mx(0,-w);p.rot+=1.5*w;p.gx+=1.5*Math.sign(g.to-g.from)}},
 wave:{d:1.9,f(p,u){const e=env(u,.2,.25);p.wing+=(-58+14*sin(u*TAU*3))*e;if(e>.4)p.eye="happy";p.blush=mx(p.blush,.5*e);p.jaw=mx(p.jaw,.3*e);p.head+=3*e}},
 wiggle:{d:1,f(p,u){const e=env(u,.1,.2);p.tail+=24*sin(u*TAU*5)*e;p.rot+=1.5*sin(u*TAU*5+1)*e}},
 spin:{d:.8,f(p,u){p.face*=cos(TAU*ease(u));const h=hop(u,10);p.y+=h.y;squash(p,h.q);p.wing-=20*sin(u*PI)}},
 giggle:{d:1.4,f(p,u){const e=env(u,.08,.25);p.eye="happy";p.blush=mx(p.blush,e);p.jaw=mx(p.jaw,.5*e*(.6+.4*sin(u*60)));p.rot+=2.5*sin(u*TAU*7)*e;p.head+=3*sin(u*TAU*7+1)*e;p.fx.push("heart")}},
 startle:{d:1.1,f(p,u){const h=hop(cl(u*1.6),9);p.y+=h.y;squash(p,h.q);p.wide+=env(u,.05,.4)*1;p.fx.push("bang");p.wing-=30*env(u,.05,.5)}},
 // asleep
 snore:{d:3,f(p,u){const e=sin(u*PI);p.head+=3*e;p.hy-=1.5*e;p.jaw=mx(p.jaw,.22*e);p.sy*=1+.02*e}},
 stir:{d:2.4,f(p,u,t,g){const e=env(u,.3,.35);p.head+=5*e;p.rot+=1.5*e*g.dir;p.x+=2*e*g.dir;p.wing-=10*e;p.jaw=mx(p.jaw,.15*ab(sin(u*TAU*2))*e)}},
 // impatient
 sigh:{d:2.2,f(p,u){const e=env(u,.3,.35);p.sy*=1-.035*e;p.head-=6*e;p.hy+=2*e;p.y+=1.5*e;p.jaw=mx(p.jaw,.2*e);p.lid=mx(p.lid,.75*e);p.wing+=8*e;p.fx.push("sweat")}},
 huff:{d:.7,f(p,u){const h=hop(u,5);p.y+=h.y;squash(p,h.q);p.fx.push("bang");p.head+=4*sin(u*PI)}},
 // talking / listening
 explain:{d:1.5,f(p,u){const e=env(u,.2,.3);p.wing+=(-30+8*sin(u*TAU*2.5))*e;p.head+=2*e}},
 nod:{d:.9,f(p,u){p.head-=4*sin(u*TAU*2)*env(u,.1,.2);p.hy+=1*sin(u*TAU*2)}},
 tilt:{d:1.4,f(p,u){const e=env(u,.25,.3);p.head+=6*e;p.gy-=.8*e}},
 wakeup:{d:2,f(p,u){const e=env(u,.25,.35);p.wing-=40*e;p.sy*=1+.05*e;p.head+=6*e;p.jaw=mx(p.jaw,.8*sin(cl(u*1.5)*PI));if(u<.6)p.eye="closed"}},
 perk:{d:.6,f(p,u){const h=hop(u,6);p.y+=h.y;squash(p,h.q);p.wide+=.8*sin(u*PI)}}
};
// which gestures each state may play, and how often (seconds between)
const POOL={
 wait:{w:{glance:3,lookUp:1.2,curious:1,hop:.8,yawn:.5,flap:.8,groom:.8,shake:.6,tap:.8,peek:1,content:1,sneeze:.25,shuffle:1.1,wave:.5,wiggle:.9},gap:[3,7.5]},
 sleep:{w:{snore:2,stir:1},gap:[5,12]},
 impatient:{w:{sigh:1.4,huff:1,glance:1},gap:[1.4,2.6]},
 speak:{w:{explain:1.2,nod:1.4,tilt:1},gap:[1.4,3.2]},
 listen:{w:{nod:1.5,tilt:1},gap:[1.8,3.5]},
 think:{w:{lookUp:1.5,tilt:1,curious:.6},gap:[1.2,2.4]},
 excited:{w:{spin:1,flap:.8},gap:[1.8,3.5]}};
const POKE={giggle:3,spin:1.4,startle:1,wave:1.2,flap:1};

// ---------- states: the continuous pose (t seconds) ----------
function base(){return{x:0,y:0,rot:0,sx:1,sy:1,face:1,body:0,hx:0,hy:0,head:0,jaw:0,wing:0,tail:0,barrel:0,legL:0,legR:0,foot:0,gx:0,gy:0,wide:0,lid:0,lidTilt:0,blush:0,eye:"open",fx:[]}}
function saccade(t,sx,sy,a,b){if(t>E.gazeT){E.gazeT=t+a+rnd()*b;E.gaze=[(rnd()*2-1)*sx,(rnd()*2-1)*sy]}return E.gaze}
const S={
 wait(p,t){p.x+=E.home;p.head+=2.5*nz(t*.5,1);p.hy+=.6*nz(t*.4,2);p.rot+=.8*nz(t*.3,5);p.wing+=2.5*nz(t*.6,4);
  p.tail+=6*sin(t*TAU/2.6);p.barrel+=4*sin(t*TAU/3.4+.5);const g=saccade(t,2.6,1.4,.8,2.4);p.gx+=g[0];p.gy+=g[1]},
 sleep(p,t){p.x+=E.home;const b=sin(t*TAU/4.4);p.head+=-9+1.2*b;p.hx-=2;p.hy+=8-1*b;p.rot-=1;p.sy*=.985+.012*b;p.eye="closed";p.fx.push("z");
  p.tail+=2*sin(t*TAU/6);p.barrel+=1.5*sin(t*TAU/5)},
 listen(p,t){p.x+=E.home;p.head+=4+1.2*nz(t*.7,3);p.hx-=2;p.rot-=1.8;p.wide+=.5;p.gx-=.6+.5*nz(t*.4,6);p.gy-=.7;p.wing-=16+3*nz(t*.8,7);
  p.tail+=5*sin(t*TAU/2)},
 // thinking it over: head cocked, eyes up and aside, arms down, the tail slow
 think(p,t){p.x+=E.home;p.head+=6+1.5*nz(t*.5,13);p.hx-=1;p.rot-=1.2;p.gx+=1.2+.4*nz(t*.6,14);p.gy-=1.6;p.wing-=6+2*nz(t*.7,15);
  p.tail+=3*sin(t*TAU/3.2)},
 speak(p,t){p.x+=E.home;
  let j;if(E.vlive)j=E.vl;   // the real voice
  else{const syl=mx(0,sin(t*TAU*3.6+2*nz(t*.8,7))),on=nz(t*.35,8)>-.55?1:0;j=(.25+.75*syl)*on*(.6+.4*nz(t*1.3,9))}
  p.jaw=j;p.head+=-3.5*j+3*nz(t*.6,10);p.hy+=1.1*j;p.wide+=.25*cl(j-.6)*2.5;
  p.tail+=7*sin(t*TAU/1.1);p.barrel+=5*sin(t*TAU/1.6);p.rot+=.8*nz(t*.5,11);p.wing+=3*nz(t*.9,12);
  const g=saccade(t,1.2,.8,1.2,2.5);p.gx+=g[0]-.4;p.gy+=g[1];
  if(E.hype){if(nz(t*.5,13)>.35)p.eye="happy";p.blush=.7;p.y-=3*ab(sin(t*PI*2.2));p.wing-=8;p.tail+=8*sin(t*TAU/.5)}
  if(E.music){const k=beat(),d=ex(-k.ph*7);p.head-=3*d;p.y-=1.5*sin(PI*k.ph)}},
 impatient(p,t){p.x+=E.home;p.lid=mx(p.lid,.45);p.lidTilt=9;p.head+=4+1*nz(t*.6,14);p.wing+=7;
  const side=sin(t*PI/.64)>0?1:-1;p.gx+=2.8*side;p.hx+=.8*side;
  p.foot+=16*mx(0,sin(t*TAU*2.2));p.tail+=10*sin(t*TAU/.32);p.fx.push(t%1.28<.64?"bang":"dots")},
 excited(p,t){const per=.46,u=(t/per)%1,h=hop(u,9);p.y+=h.y;squash(p,h.q);p.legL+=mx(0,-h.y)*.3;p.legR+=mx(0,-h.y)*.3;
  p.eye="happy";p.jaw=.55+.25*sin(t*TAU/per);p.blush=1;p.wing+=-15-23*(.5+.5*sin(t*TAU/per*2));p.tail+=30*sin(t*TAU/per);
  p.head+=5*sin(t*TAU/(per*2));p.barrel+=8*sin(t*TAU/per);p.fx.push("spark");p.x+=E.home},
 dance(p,t){const k=beat(),b=k.b,ph=k.ph,n=k.n,A=.55+.65*k.level,dip=ex(-ph*7),up=sin(PI*ph),s2=sin(PI*b),c2=cos(PI*b);
  const phrase=Math.floor(b/8);
  if(phrase!==E.phrase){E.phrase=phrase;E.move=pickMove(k.level,E.move);E.spinAt=rnd()<.3?phrase:-1}
  p.x+=E.home*.5;p.y-=4*A*up;squash(p,.05*A*dip);p.head-=4*A*dip;p.hy+=1.2*A*dip;
  p.tail+=16*A*s2;p.barrel+=7*s2;p.blush=.55;p.gx-=1.5*s2;p.fx.push("notes");
  if(n%4===0&&ph<.6)p.eye="happy";
  M[E.move](p,{b,ph,n,A,dip,up,s2,c2,lv:k.level});
  const bp=b-phrase*8;if(E.spinAt===phrase&&bp>=7){const u=bp-7;p.face*=cos(TAU*ease(u));p.y-=10*sin(PI*u);p.wing-=20*sin(PI*u)}}
};
// dance moves, one per 8-beat phrase
const M={
 groove(p,k){p.head-=4*k.A*k.dip;p.foot+=18*k.A*mx(0,1-k.ph*3);p.wing-=8*k.up},
 sway(p,k){p.x+=7*k.A*k.s2;p.rot+=3.5*k.A*k.s2;p.body-=1.5*k.s2;p.head-=2.5*k.s2;p.legL+=4*k.A*mx(0,k.s2);p.legR+=4*k.A*mx(0,-k.s2);p.wing-=12*k.A*mx(0,-k.s2)},
 step(p,k){const lift=7*k.A*k.up;if(k.n%2)p.legR+=lift;else p.legL+=lift;p.x+=4*k.A*k.c2;p.rot+=2*k.A*k.c2;if(k.n%2)p.wing-=20*k.up;p.head+=2*k.s2},
 paws(p,k){p.wing+=-10-38*k.A*ex(-k.ph*4);if(k.n%2)p.jaw=mx(p.jaw,.75*k.dip);p.y-=3*k.A*k.up;p.head+=3*k.dip},
 bounce(p,k){p.y-=12*k.A*k.up;squash(p,.06*k.dip);p.legL+=3*k.up*k.A;p.legR+=3*k.up*k.A;p.wing-=15*k.up;p.foot+=8*k.up},
 headbang(p,k){p.head+=6-15*k.A*k.dip;p.hy+=3*k.dip;p.rot-=2*k.dip;p.eye="happy";p.tail+=12*k.s2;p.wing-=10*k.dip},
 twist(p,k){p.rot+=4.5*k.A*k.s2;p.body-=3*k.A*k.s2;p.head+=3*k.s2;p.legL+=5*k.A*mx(0,k.s2);p.legR+=5*k.A*mx(0,-k.s2);p.foot+=10*mx(0,-k.s2);p.x+=2*k.s2},
 airpaws(p,k){p.wing+=-52+14*k.s2*k.A;p.rot+=2.5*k.s2;p.x+=4*k.s2;p.jaw=mx(p.jaw,.35+.35*k.dip);p.eye="happy";p.head+=4+2*k.s2},
 strut(p,k){p.hx-=6*k.A*k.dip-2;p.head-=3*k.dip;p.wing-=16*ab(k.s2);p.jaw=mx(p.jaw,.3*k.dip);p.foot+=10*k.dip},
 shimmy(p,k){const w=TAU*k.b*2;p.rot+=2*sin(w)*k.A;p.body+=2.5*sin(w+1);p.wing+=-20-6*sin(w*2);p.tail+=14*sin(w)},
 shout(p,k){p.jaw=mx(p.jaw,(k.n%2?.9:.5)*k.dip);p.head+=5*k.dip;p.hx-=2*k.dip;p.wide+=.4*k.dip;p.wing-=12*k.dip;p.foot+=14*k.dip}
};
function pickMove(lv,prev){const w={groove:1.2,sway:1.4,twist:1,strut:.9,shout:.7};
 if(lv>.25)Object.assign(w,{step:1.2,paws:1,shimmy:.8});
 if(lv>.55)Object.assign(w,{bounce:1,headbang:.8,airpaws:1});
 delete w[prev];return pick(w)}

// ---------- engine ----------
const E={s:"sleep",prev:"",hype:false,music:false,cur:null,g:null,nextG:0,home:0,gazeT:0,gaze:[0,0],blinkAt:2,blinkT:-1,blink2:false,
 phrase:-1,move:"groove",spinAt:-1,vl:0,vlive:false,ext:0,extAt:-1e9,sentY:0,sentAt:0,pulseN:-1,rm:false};
try{const q=matchMedia("(prefers-reduced-motion: reduce)");E.rm=q.matches;q.addEventListener("change",()=>{E.rm=q.matches})}catch(e){}
let R=null;
function bind(svg){const q=c=>svg.querySelector(c);
 R={svg,c:{},root:q(".k-root"),x:q(".k-x"),body:q(".k-body"),head:q(".k-head"),jaw:q(".k-jaw"),mouth:q(".k-mouth"),wing:q(".k-wing"),tail:q(".k-tail"),
  barrel:q(".k-barrel"),legL:q(".k-legL"),legR:q(".k-legR"),foot:q(".k-footR"),eo:q(".k-eo"),pup:q(".k-pupils"),lid:q(".k-lid"),lidL:q(".k-lidL"),lidR:q(".k-lidR"),blush:q(".k-blush")};
 E.cur=null}
const f2=v=>Math.round(v*100)/100,f3=v=>Math.round(v*1000)/1000;
const Ro=(a,x,y)=>ab(a)<.01?"":`rotate(${f2(a)} ${x} ${y})`,Tr=(x,y)=>ab(x)<.01&&ab(y)<.01?"":`translate(${f2(x)} ${f2(y)})`;
const Sc=(sx,sy,x,y)=>ab(sx-1)<.001&&ab(sy-1)<.001?"":`translate(${x} ${y}) scale(${f3(sx)} ${f3(sy)}) translate(${-x} ${-y})`;
const J=(...a)=>a.filter(Boolean).join(" ");
function put(el,k,v){if(el&&R.c[k]!==v){R.c[k]=v;if(v)el.setAttribute("transform",v);else el.removeAttribute("transform")}}
function attr(el,k,n,v){if(el&&R.c[k]!==v){R.c[k]=v;el.setAttribute(n,v)}}
function sty(el,k,n,v){if(el&&R.c[k]!==v){R.c[k]=v;el.style[n]=v}}

function startG(name,t,force){const g=G[name];if(!g||(E.g&&!force))return;
 const o={name,t0:t,d:g.d,dir:rnd()<.5?-1:1};
 if(name==="shuffle"){o.from=E.home;o.to=cl(E.home+(rnd()<.5?-1:1)*(4+rnd()*4),-9,9);if(ab(o.to-o.from)<3)o.to=-o.from}
 E.g=o}
function enter(s,from,t){
 const pool=POOL[s];E.nextG=t+(pool?pool.gap[0]*.6:3);
 if(E.g&&E.g.name!=="giggle"&&E.g.name!=="spin")E.g=null;
 if(from==="sleep"&&s!=="sleep")startG("wakeup",t,true);
 else if(s==="listen"||s==="think"&&from==="listen")startG("perk",t,true);   // heard you: a little hop
 else if(s==="impatient")startG("huff",t,true);
 if(s==="dance"){E.phrase=-1}
 beatRun(E.music&&s!=="sleep"||s==="dance")}

function step(t,dt){
 if(E.s!==E.prev){enter(E.s,E.prev,t);E.prev=E.s}
 beatRun(E.music&&E.s!=="sleep"||E.s==="dance");
 // speech level from Piper's own audio element, when there is one
 E.vlive=false;
 if(E.s==="speak"&&performance.now()-E.extAt<300){const lv=E.ext;E.vl=lv>E.vl?lv*.7+E.vl*.3:E.vl*.72+lv*.28;E.vlive=true}   // fed by voice() (the phone app)
 else if(E.s==="speak"){const a=window.piperAudio&&window.piperAudio();
  if(a&&!a.paused&&vtap.attach(a)&&vtap.an){vtap.an.getByteTimeDomainData(vtap.w);let s=0;for(const v of vtap.w){const d=(v-128)/128;s+=d*d}
   const lv=cl((Math.sqrt(s/vtap.w.length)-.012)*7);E.vl=lv>E.vl?lv*.7+E.vl*.3:E.vl*.72+lv*.28;E.vlive=true}}
 const p=base();(S[E.s]||S.wait)(p,t);
 // gestures
 const pool=POOL[E.s];
 if(!E.g&&pool&&!E.rm&&t>E.nextG){startG(pick(pool.w),t);E.nextG=t+pool.gap[0]+rnd()*(pool.gap[1]-pool.gap[0])}
 if(E.g){const u=(t-E.g.t0)/E.g.d;if(u>=1){E.g=null;if(pool)E.nextG=mx(E.nextG,t+pool.gap[0]*.5)}else G[E.g.name].f(p,u,t,E.g)}
 // breathing (not eased: it's already smooth)
 const br=sin(t*TAU/(E.s==="sleep"?4.4:3.2));
 // blinks
 let open=1;
 if(E.s!=="sleep"){if(E.blinkT<0&&t>E.blinkAt){E.blinkT=t;E.blink2=rnd()<.15}
  if(E.blinkT>=0){const v=(t-E.blinkT)/.16;if(v>=1){if(E.blink2){E.blink2=false;E.blinkT=t+.08}else{E.blinkT=-1;E.blinkAt=t+(E.s==="listen"?3.5:1.8)+rnd()*4}}else if(v>0)open=mx(.08,1-sin(v*PI))}}
 if(E.rm){const n=base();for(const k in n)if(typeof n[k]==="number"&&k!=="jaw"&&k!=="blush"&&k!=="lid")p[k]=n[k]+(p[k]-n[k])*.25}
 // ease every number toward the target (faster for dancing so it stays on the beat; gaze jumps like real eyes)
 const tau=E.s==="sleep"?.35:E.s==="dance"?.035:E.s==="excited"?.05:.08,kk=1-ex(-dt/tau),kg=1-ex(-dt/.045);
 const c=E.cur||(E.cur=Object.assign(base(),p));
 for(const k in p)if(typeof p[k]==="number")c[k]+=(p[k]-c[k])*(k==="gx"||k==="gy"||k==="jaw"&&E.s==="speak"?kg:kk);
 c.face=p.face;   // spins turn on the spot, not eased
 render(c,p,br,open)}

function render(c,p,br,open){
 const r=R,fx=E.s,svg=r.svg;
 if(svg.dataset.s!==fx)svg.dataset.s=fx;
 const eye=p.eye;if(svg.dataset.e!==eye)svg.dataset.e=eye;
 const fxs=p.fx.join(" ");if((svg.getAttribute("data-fx")||"")!==fxs)svg.setAttribute("data-fx",fxs);
 put(r.root,"root",J(Tr(c.x,c.y),Ro(c.rot,108,234),Sc(c.sx*c.face,c.sy,108,234)));
 put(r.x,"x",Tr(c.x,c.y));
 const bR=Ro(c.body,112,210);
 put(r.body,"body",J(bR,Sc(1+.012*br,1+.028*br,112,210)));
 put(r.head,"head",J(bR,Tr(c.hx,c.hy-1.1*br),Ro(c.head,88,112)));
 put(r.tail,"tail",J(bR,Ro(c.tail,148,154)));
 const j=cl(c.jaw,0,1.1);put(r.jaw,"jaw",Tr(0,8.5*j));put(r.mouth,"mouthT",Sc(1,.35+.95*j,82,100));sty(r.mouth,"mouth","opacity",j>.1?"1":"0");
 put(r.wing,"wing",Ro(c.wing,122,150));
 put(r.barrel,"barrel",Ro(c.barrel,66,132));
 put(r.legL,"legL",Tr(0,-c.legL));put(r.legR,"legR",Tr(0,-c.legR));put(r.foot,"foot",Ro(c.foot,132,231));
 put(r.eo,"eo",Sc(1,open,0,78.5));
 const w=1+.2*cl(c.wide,0,1.2);put(r.pup,"pup",J(Tr(c.gx,c.gy),Sc(w,w,83.5,78.5)));
 const ld=cl(c.lid);attr(r.lid,"lidv","display",ld>.02?"inline":"none");
 if(ld>.02){put(r.lidL,"lidL",J(Tr(0,13*ld),Ro(c.lidTilt,67,78)));put(r.lidR,"lidR",J(Tr(0,13*ld),Ro(-c.lidTilt,100,79)))}
 sty(r.blush,"blush","opacity",String(f2(cl(c.blush)*.75)));
 // the stage's shadow follows hops (dashx.js listens for foxframe); the glow pulses on the beat while dancing
 const ms=performance.now();
 if(ab(c.y-E.sentY)>.8&&ms-E.sentAt>70||(ab(c.y)<.5&&ab(E.sentY)>=.5)){E.sentY=c.y;E.sentAt=ms;
  document.dispatchEvent(new CustomEvent("foxframe",{detail:{anim:"move",bob:c.y,ms:70}}))}
 if(E.s==="dance"){const k=beat(),half=k.n*2+(k.ph<.5?0:1);if(half!==E.pulseN){E.pulseN=half;const fp=document.getElementById("foxpanel");
  if(fp)fp.style.setProperty("--pulse",k.ph<.5?String(f2(.3+.4*k.level)):".12");
  svg.style.setProperty("--knote",f2(BT.P*4)+"s")}}}

let lastMs=0;
function loop(ms){requestAnimationFrame(loop);
 if(!R||!R.svg.isConnected)return;
 const slp=document.querySelector("#sleep.on");
 let fps=slp?4:E.s==="sleep"?12:E.s==="dance"||E.s==="excited"?40:30;
 if(document.body.classList.contains("fx-light"))fps=mn(fps,20);
 if(ms-lastMs<1000/fps-2)return;
 const dt=mn(.1,(ms-lastMs)/1000);lastMs=ms;step(ms/1000,dt)}
requestAnimationFrame(loop);

window.Karu={
 svg:()=>SVG,
 // draw (or keep) Karu in `box` and set his state; p: {hype, music} from dash.html (frame index i is the old two-frame flip, unused now)
 frame(box,anim,i,p){
  let s=box.firstElementChild;
  if(!s||!s.classList||!s.classList.contains("karu")){box.innerHTML=SVG;s=box.firstElementChild}
  if(!R||R.svg!==s)bind(s);
  E.s=S[anim]?anim:"wait";E.hype=!!(p&&p.hype);E.music=!!(p&&p.music)},
 lift:()=>E.cur?E.cur.y:0,
 poke(){startG(pick(POKE),performance.now()/1000,true)},   // a tap on him: giggle, spin, startle, wave, flap
 cue(name){if(G[name])startG(name,performance.now()/1000,true);else if(M[name])E.move=name},   // a gesture now, or the dance move for this phrase
 newTrack(){BT.odf.length=0;BT.tm.length=0;BT.pend=0},      // a new song: forget the old onsets, keep the tempo as a first guess
 get beat(){const k=beat();return{bpm:f2(60/BT.P),ph:f2(k.ph),live:k.live,level:f2(k.level),move:E.move}},
 gestures:()=>Object.keys(G),
 voice(v){E.ext=cl(+v||0);E.extAt=performance.now()}   // the phone app's speech level (0..1), when it plays the voice itself
};
})();
