// Weather scenes: the dashboard background (Background: Weather, the default) shows the REAL current weather and
// time of day -- 5 times of day (night, dawn, day, golden hour, dusk, from today's real sunrise/sunset) x 7 conditions
// (clear, partly cloudy, overcast, fog, rain, storm, snow), with rain/snow intensity and wind on top: calm = slow,
// light drift; windy = fast clouds, slanted rain, swirling snow. Data: /dash/weather (Open-Meteo, see dashdata.py).
//
// Drawing: one canvas, at most 30 fps (2 fps with Effects: Light, a still frame with Effects: Off), paused while the
// screen sleeps or the tab is hidden. The sky gradient + sun/moon and the mountain ridges are drawn once into
// offscreen canvases and only blitted per frame; clouds are pre-rendered sprites.
//
// Preview any scene: /dash?scene=dusk-rain&wind=40&intensity=1 (tod-cond; wind km/h; intensity 0-1).
// All of them side by side: /scene-preview (scene_preview.html), which uses SceneArt below directly.
(()=>{
const TODS=["night","dawn","day","golden","dusk"],CONDS=["clear","partly","cloudy","fog","rain","storm","snow"];
// sky gradients [top, middle, horizon]: [clear, overcast]
const PAL={night:[["#02040c","#0a1330","#1d2a57"],["#07090f","#12161f","#222833"]],
 dawn:[["#1b2950","#b25f88","#f4ae8a"],["#272c3a","#615b6d","#9a888c"]],
 day:[["#1660c2","#4a9de6","#b4ddf7"],["#56657a","#8292a3","#b4bfca"]],
 golden:[["#24427f","#dc7f4d","#ffd49a"],["#45485a","#8a7a76","#bea28e"]],
 dusk:[["#0d0b26","#4f2767","#cf5f78"],["#191823","#38303f","#665060"]]};
const CLOUD={night:"#4d5770",dawn:"#ffd2cc",day:"#ffffff",golden:"#ffdcb6",dusk:"#e19aae"};
const rgb=h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16));
const mix=(a,b,t)=>{const A=rgb(a),B=rgb(b);return "#"+A.map((v,i)=>Math.round(v+(B[i]-v)*t).toString(16).padStart(2,"0")).join("")};
const rgba=(h,a)=>{const [r,g,b]=rgb(h);return `rgba(${r},${g},${b},${a})`};
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
function rng(seed){let s=seed>>>0||1;return()=>((s=Math.imul(s^(s>>>15),2246822519)^Math.imul(s^(s>>>13),3266489917))>>>0)/4294967296}

// ---------- weather + clock -> scene parameters ----------
function classify(w,now){
 const c=(w&&w.current)||{},d=(w&&w.daily)||{},code=c.weather_code??0,cc=c.cloud_cover??(code>=3?90:code>=1?45:5);
 let cond=code>=95?"storm":(code>=71&&code<=77)||code===85||code===86?"snow":(code>=51&&code<=67)||(code>=80&&code<=82)?"rain":
  code===45||code===48?"fog":code===3||cc>78?"cloudy":code>=1||cc>25?"partly":"clear";
 const INT={51:.3,53:.4,55:.5,56:.4,57:.5,61:.5,63:.75,65:1,66:.6,67:1,80:.55,81:.8,82:1,71:.4,73:.7,75:1,77:.5,85:.6,86:1,95:.9,96:1,99:1};
 const sr=d.sunrise&&d.sunrise[0]?new Date(d.sunrise[0]):null,ss=d.sunset&&d.sunset[0]?new Date(d.sunset[0]):null;
 return {cond,intensity:INT[code]??.6,cover:cc/100,wind:c.wind_speed_10m||0,dir:c.wind_direction_10m??270,...timeOfDay(now,sr,ss)}}
function timeOfDay(now,sr,ss){
 const day0=new Date(now);day0.setHours(0,0,0,0);
 if(!sr||isNaN(sr)){sr=new Date(day0);sr.setHours(7,0)}if(!ss||isNaN(ss)){ss=new Date(day0);ss.setHours(18,0)}
 const t=now.getTime(),a=sr.getTime(),b=ss.getTime(),M=60000;
 const tod=t<a-50*M||t>b+45*M?"night":t<a+50*M?"dawn":t<b-95*M?"day":t<b-15*M?"golden":"dusk";
 const sunFrac=clamp((t-a)/(b-a),0,1);
 const nightLen=24*3600000-(b-a),nightFrac=clamp((((t-b)%86400000)+86400000)%86400000/nightLen,0,1);
 return {tod,sunFrac,nightFrac,moonPhase:moonPhase(now)}}
function moonPhase(d){const syn=29.530588853,ref=Date.UTC(2000,0,6,18,14);return(((d.getTime()-ref)/86400000/syn)%1+1)%1}   // 0 new, .5 full

// ---------- one scene: build (sprites, particles) + step + draw ----------
function makeState(w,h,p){
 const R=rng(Math.round(w*7+h*13)),S={w,h,p,t:0,flash:0,nextFlash:3+R()*6,R};
 const over=["cloudy","fog","rain","storm","snow"].includes(p.cond);
 const dark=p.cond==="storm"?.45:p.cond==="rain"?.25*p.intensity:0;
 const pal=PAL[p.tod][over?1:0].map(c=>dark?mix(c,"#05070b",dark):c);
 S.pal=pal;S.over=over;
 // wind: where it blows TO (meteorological direction is where it comes FROM); calm drift never quite stops
 const toRight=Math.sin(p.dir*Math.PI/180)<0?1:-1;
 S.vx=toRight*(4+p.wind*1.1);S.windy=p.wind>=28;
 S.bg=skyLayer(w,h,p,pal,over);
 S.ridges=ridgeLayer(w,h,p,pal,R);
 // stars: night and the dark ends of dawn/dusk, fewer through clouds
 const starVis=p.tod==="night"?1:p.tod==="dusk"||p.tod==="dawn"?.35:0;
 const nStars=Math.round(starVis*(p.cond==="clear"?430:p.cond==="partly"?240:p.cond==="fog"?0:30)*(w*h)/(1920*1080));
 S.stars=Array.from({length:nStars},()=>{const q=R();return {x:R()*w,y:Math.pow(R(),1.5)*h*.66,r:q<.7?.7+R()*.9:q<.95?1.5+R()*1.1:2.6+R()*1.4,hero:q>=.95,tw:.4+R()*1.8,ph:R()*6.3}});
 S.starSpr=starSprite();
 S.shoot=null;S.nextShoot=starVis===1&&(p.cond==="clear"||p.cond==="partly")?6+R()*14:Infinity;
 // clouds: count from the real cloud cover; colour from the time of day, darker with rain/storm
 let col=CLOUD[p.tod];if(over)col=mix(col,"#5c6472",p.tod==="night"?.2:.45);if(p.cond==="storm")col=mix(col,"#2b2f38",.55);
 const n={clear:p.cover>.12?2:0,partly:5+Math.round(p.cover*6),cloudy:12,fog:4,rain:13,storm:15,snow:10}[p.cond];
 S.clouds=Array.from({length:n},(_,i)=>{const depth=i%3,sc=(.55+R()*.6)*(1-depth*.2)*Math.min(1.25,w/1400);
  return {spr:cloudSprite(Math.round(380*sc),col,over?.7:.85,R),x:R()*w*1.3-w*.15,y:h*(.04+R()*(over?.42:.34))+depth*h*.04,v:1-depth*.3}});
 if(over)S.veil=col;
 // rain / snow
 const pr=p.cond==="rain"?Math.round((90+380*p.intensity)*w/1920):p.cond==="storm"?Math.round(480*w/1920):0;
 S.rain=Array.from({length:pr},()=>({x:R()*w,y:R()*h,l:12+R()*16,s:.85+R()*.4}));
 const ns=p.cond==="snow"?Math.round((60+200*p.intensity)*w/1920):0;
 S.snow=Array.from({length:ns},()=>({x:R()*w,y:R()*h,r:1+R()*2.4,s:.5+R()*.8,ph:R()*6.3}));
 S.fog=p.cond==="fog"||(p.cond==="rain"&&p.intensity>.8)?Array.from({length:5},(_,i)=>({x:R()*w,y:h*(.5+i*.09),rx:w*(.35+R()*.3),ry:h*(.05+R()*.04),a:.14+R()*.12,v:.4+R()*.6})):[];
 return S}

function skyLayer(w,h,p,pal,over){
 const c=document.createElement("canvas");c.width=w;c.height=h;const x=c.getContext("2d");
 const g=x.createLinearGradient(0,0,0,h*.78);g.addColorStop(0,pal[0]);g.addColorStop(.55,pal[1]);g.addColorStop(1,pal[2]);
 x.fillStyle=g;x.fillRect(0,0,w,h);
 const night=p.tod==="night";
 // sun on today's real arc (low and warm at dawn/golden/dusk); behind overcast only a diffuse glow
 if(!night&&p.cond!=="storm"){
  const f=p.sunFrac,sx=w*(.1+.8*f),sy=h*(.7-.52*Math.sin(Math.PI*f)),r=Math.min(w,h)*(p.tod==="day"?.045:.06);
  const warm=p.tod==="day"?"#fff6d8":p.tod==="golden"?"#ffc77a":"#ff9a6a",glow=over?.22:.55;
  const gg=x.createRadialGradient(sx,sy,0,sx,sy,r*(over?12:8));gg.addColorStop(0,rgba(warm,glow));gg.addColorStop(1,rgba(warm,0));
  x.fillStyle=gg;x.fillRect(0,0,w,h);
  if(!over||p.cond==="snow"&&p.cover<.9){x.fillStyle=rgba(warm,over?.5:1);x.beginPath();x.arc(sx,sy,r,0,7);x.fill()}}
 // the Milky Way: a soft diagonal band of glow and dust-fine stars, clear (fainter: partly cloudy) nights only
 if(night&&(p.cond==="clear"||p.cond==="partly")){
  const R=rng(9001),a=p.cond==="clear"?1:.5,ang=-.42,cx0=w*.55,cy0=h*.3,len=Math.hypot(w,h);
  x.save();x.translate(cx0,cy0);x.rotate(ang);
  for(const [wd,al] of [[h*.22,.05],[h*.11,.06],[h*.05,.05]]){const g=x.createLinearGradient(0,-wd,0,wd);
   g.addColorStop(0,"rgba(190,200,255,0)");g.addColorStop(.5,`rgba(200,205,255,${al*a})`);g.addColorStop(1,"rgba(190,200,255,0)");x.fillStyle=g;x.fillRect(-len/2,-wd,len,wd*2)}
  for(let i=0;i<Math.round(900*a*w/1920);i++){const u=(R()-.5)*len,v=(R()+R()+R()-1.5)*h*.09;x.fillStyle=`rgba(235,238,255,${(.15+R()*.45)*a})`;x.fillRect(u,v,R()<.85?.8:1.4,R()<.85?.8:1.4)}
  x.restore()}
 // the moon in its real phase: big, with a wide soft halo, a faint earthshine dark side and a few craters
 if(night&&p.cond!=="storm"&&p.cond!=="fog"){
  const f=p.nightFrac,r=Math.min(w,h)*.085;
  let fx2=.1+.62*f;if(fx2>.3&&fx2<.52)fx2=fx2<.41?.3:.52;   // keep clear of Karu (centre-left) and the widgets (right)
  const mx=w*fx2,my=h*(.3-.12*Math.sin(Math.PI*f));
  const lit=(1-Math.cos(p.moonPhase*2*Math.PI))/2,a=over?.4:1;
  for(const [rr,al] of [[r*10,.10],[r*3.2,.22],[r*1.6,.25]]){const gg=x.createRadialGradient(mx,my,r*.9,mx,my,rr);
   gg.addColorStop(0,`rgba(225,232,255,${al*(.35+.65*lit)*a})`);gg.addColorStop(1,"rgba(225,232,255,0)");x.fillStyle=gg;x.fillRect(mx-rr,my-rr,rr*2,rr*2)}
  x.save();x.beginPath();x.arc(mx,my,r,0,7);x.clip();
  x.fillStyle=`rgba(150,160,195,${.16*a})`;x.fillRect(mx-r,my-r,2*r,2*r);   // earthshine
  const k=Math.cos(p.moonPhase*2*Math.PI),waxing=p.moonPhase<.5;   // the lit part: half-disc + terminator ellipse
  x.beginPath();x.arc(mx,my,r,-Math.PI/2,Math.PI/2,!waxing);x.ellipse(mx,my,Math.abs(k)*r,r,0,Math.PI/2,-Math.PI/2,(k>0)===waxing);x.closePath();x.clip();
  const lg=x.createRadialGradient(mx-r*.25,my-r*.25,r*.1,mx,my,r);lg.addColorStop(0,`rgba(255,252,240,${a})`);lg.addColorStop(1,`rgba(232,226,206,${a})`);
  x.fillStyle=lg;x.fillRect(mx-r,my-r,2*r,2*r);
  const CR=rng(77);for(let i=0;i<9;i++){const cr=r*(.06+CR()*.16),ca=CR()*6.3,cd=CR()*r*.75;x.fillStyle=`rgba(190,182,160,${.28*a})`;x.beginPath();x.arc(mx+Math.cos(ca)*cd,my+Math.sin(ca)*cd,cr,0,7);x.fill()}
  x.restore()}
 return c}

function ridgeLayer(w,h,p,pal,R){
 // three soft mountain ridges (a long way off): colours fade into the horizon (aerial perspective)
 const c=document.createElement("canvas");c.width=w;c.height=h;const x=c.getContext("2d");
 const base=p.tod==="night"?"#04060c":p.tod==="day"?"#1d3550":p.tod==="golden"?"#3a2a3c":"#1c1530";
 const layers=[[.66,.075,.55],[.75,.06,.72],[.85,.04,.88]];
 layers.forEach(([y0,amp,t],li)=>{
  const ph=[R()*6,R()*6,R()*6],col=mix(pal[2],base,t);
  const g=x.createLinearGradient(0,h*(y0-amp),0,h);g.addColorStop(0,col);g.addColorStop(1,mix(col,base,.5));
  x.fillStyle=g;x.beginPath();x.moveTo(0,h);
  for(let i=0;i<=120;i++){const u=i/120,yy=h*(y0-amp*(.55*Math.sin(u*5.1+ph[0])+.3*Math.sin(u*11.3+ph[1])+.15*Math.sin(u*23.7+ph[2])+.4)*(li===0?1.15:1));x.lineTo(u*w,yy)}
  x.lineTo(w,h);x.closePath();x.fill()});
 return c}

function starSprite(){
 const c=document.createElement("canvas"),N=48;c.width=c.height=N;const x=c.getContext("2d"),m=N/2;
 const g=x.createRadialGradient(m,m,0,m,m,m);g.addColorStop(0,"rgba(255,255,255,1)");g.addColorStop(.12,"rgba(235,240,255,.9)");g.addColorStop(.35,"rgba(200,215,255,.18)");g.addColorStop(1,"rgba(200,215,255,0)");
 x.fillStyle=g;x.fillRect(0,0,N,N);
 x.strokeStyle="rgba(235,240,255,.55)";x.lineWidth=1.2;x.beginPath();x.moveTo(m,2);x.lineTo(m,N-2);x.moveTo(2,m);x.lineTo(N-2,m);x.stroke();
 return c}

function cloudSprite(W,col,alpha,R){
 const H=Math.round(W*.5),c=document.createElement("canvas");c.width=W;c.height=H;const x=c.getContext("2d");
 const puffs=6+Math.floor(R()*4);
 const base=x.createRadialGradient(W/2,H*.7,0,W/2,H*.7,W*.42);base.addColorStop(0,rgba(col,alpha*.8));base.addColorStop(1,rgba(col,0));   // a soft flat base under the puffs
 x.save();x.translate(W/2,H*.7);x.scale(1,.32);x.translate(-W/2,-H*.7);x.fillStyle=base;x.beginPath();x.arc(W/2,H*.7,W*.42,0,7);x.fill();x.restore();
 for(let i=0;i<puffs;i++){const u=(i+.5)/puffs,cx=W*(.12+.76*u),cy=H*(.62-.28*Math.sin(Math.PI*u)*(.7+R()*.5)),r=H*(.22+R()*.2);
  const g=x.createRadialGradient(cx,cy,0,cx,cy,r);g.addColorStop(0,rgba(col,alpha*.9));g.addColorStop(.45,rgba(col,alpha*.6));g.addColorStop(1,rgba(col,0));
  x.fillStyle=g;x.beginPath();x.arc(cx,cy,r,0,7);x.fill()}
 return c}

function step(S,dt){
 const {w,h,p}=S;S.t+=dt;
 for(const c of S.clouds){c.x+=S.vx*c.v*dt;const cw=c.spr.width;if(S.vx>0&&c.x>w)c.x=-cw;else if(S.vx<0&&c.x<-cw)c.x=w}
 const slant=S.vx*(S.windy?9:4);
 for(const d of S.rain){d.y+=1100*d.s*dt;d.x+=slant*dt;if(d.y>h){d.y=-d.l;d.x=S.R()*w*1.2-w*.1}if(d.x>w+20)d.x-=w+40;else if(d.x<-20)d.x+=w+40}
 for(const f of S.snow){f.y+=(38+40*f.s)*dt;f.x+=(S.vx*.8+Math.sin(S.t*1.3+f.ph)*(S.windy?40:14))*dt;if(f.y>h){f.y=-4;f.x=S.R()*w}if(f.x>w+5)f.x=-5;else if(f.x<-5)f.x=w+5}
 for(const f of S.fog){f.x+=S.vx*.35*f.v*dt;if(f.x-f.rx>w)f.x=-f.rx;else if(f.x+f.rx<0)f.x=w+f.rx}
 S.nextShoot-=dt;
 if(S.nextShoot<=0){S.nextShoot=18+S.R()*30;const dir=S.R()<.5?-1:1;S.shoot={x:w*(.2+S.R()*.6),y:h*(.05+S.R()*.2),vx:dir*w*.55,vy:h*.28,life:0,dur:.9}}
 if(S.shoot){S.shoot.life+=dt;S.shoot.x+=S.shoot.vx*dt;S.shoot.y+=S.shoot.vy*dt;if(S.shoot.life>S.shoot.dur)S.shoot=null}
 if(p.cond==="storm"){S.flash=Math.max(0,S.flash-dt*3.2);S.nextFlash-=dt;if(S.nextFlash<=0){S.flash=1;S.nextFlash=5+S.R()*10}}}

function draw(S,x){
 const {w,h}=S;x.drawImage(S.bg,0,0);
 x.fillStyle="#fff";
 for(const s of S.stars){const tw=.5+.5*Math.sin(S.t*s.tw+s.ph);
  if(s.hero){const z=s.r*7*(.8+.25*tw);x.globalAlpha=.55+.45*tw;x.drawImage(S.starSpr,s.x-z/2,s.y-z/2,z,z)}
  else{x.globalAlpha=.35+.65*tw;x.beginPath();x.arc(s.x,s.y,s.r*.6,0,7);x.fill()}}
 x.globalAlpha=1;
 if(S.shoot){const k=S.shoot,f=Math.sin(Math.PI*k.life/k.dur),tx=k.x-k.vx*.22,ty=k.y-k.vy*.22,g=x.createLinearGradient(k.x,k.y,tx,ty);
  g.addColorStop(0,`rgba(255,255,255,${.9*f})`);g.addColorStop(1,"rgba(255,255,255,0)");x.strokeStyle=g;x.lineWidth=2;x.beginPath();x.moveTo(k.x,k.y);x.lineTo(tx,ty);x.stroke()}
 if(S.veil){const g=x.createLinearGradient(0,0,0,h*.62);g.addColorStop(0,rgba(S.veil,.45));g.addColorStop(1,rgba(S.veil,0));x.fillStyle=g;x.fillRect(0,0,w,h*.62)}
 for(const c of S.clouds)x.drawImage(c.spr,c.x,c.y);
 x.drawImage(S.ridges,0,0);
 for(const f of S.fog){const g=x.createRadialGradient(f.x,f.y,0,f.x,f.y,f.rx);g.addColorStop(0,`rgba(214,220,228,${f.a})`);g.addColorStop(1,"rgba(214,220,228,0)");
  x.fillStyle=g;x.save();x.translate(f.x,f.y);x.scale(1,f.ry/f.rx);x.translate(-f.x,-f.y);x.beginPath();x.arc(f.x,f.y,f.rx,0,7);x.fill();x.restore()}
 if(S.rain.length){const sl=S.vx*(S.windy?9:4)/1100;x.strokeStyle="rgba(205,218,238,.38)";x.lineWidth=1.1;x.beginPath();
  for(const d of S.rain){x.moveTo(d.x,d.y);x.lineTo(d.x+sl*d.l,d.y+d.l)}x.stroke()}
 if(S.snow.length){x.fillStyle="rgba(255,255,255,.85)";x.beginPath();for(const f of S.snow){x.moveTo(f.x+f.r,f.y);x.arc(f.x,f.y,f.r,0,7)}x.fill()}
 if(S.flash>0){x.fillStyle=`rgba(225,232,255,${(S.flash*S.flash*.55).toFixed(3)})`;x.fillRect(0,0,w,h)}}

window.SceneArt={TODS,CONDS,classify,timeOfDay,moonPhase,makeState,step,draw};

// ---------- the live background ----------
const cv=document.getElementById("scene");if(!cv)return;
const ctx=cv.getContext("2d");
const Q=new URLSearchParams(location.search),force=Q.get("scene");
let W=null,S=null,sig="",last=0,raf=0,lastBuild=0;
const on=()=>document.body.classList.contains("bg-weather");
const fx=()=>document.body.classList.contains("fx-off")?"off":document.body.classList.contains("fx-light")?"light":"full";
const asleep=()=>!!(window.DASH&&window.DASH.mode==="sleep")||document.hidden;
function params(){
 const p=classify(W,new Date());
 if(force){const [t,c]=force.split("-");if(TODS.includes(t))p.tod=t;if(CONDS.includes(c))p.cond=c}
 if(Q.has("wind"))p.wind=+Q.get("wind");if(Q.has("intensity"))p.intensity=clamp(+Q.get("intensity"),0,1);
 return p}
function build(){
 const res=Math.min(1,1600/innerWidth),w=Math.round(innerWidth*res),h=Math.round(innerHeight*res);
 const p=params();cv.width=w;cv.height=h;S=makeState(w,h,p);for(let i=0;i<45;i++)step(S,1/30);   // settle the particles
 sig=JSON.stringify([w,h,p.tod,p.cond,Math.round(p.intensity*4),Math.round(p.wind/10),Math.round(p.sunFrac*20),Math.round(p.nightFrac*20)]);lastBuild=Date.now();
 document.body.dataset.scene=p.tod+"-"+p.cond;draw(S,ctx)}
function frame(ts){
 raf=0;if(!on())return;
 const mode=fx(),gap=mode==="full"?1000/30:mode==="light"?500:Infinity;
 if(!asleep()&&ts-last>=gap){const dt=Math.min(.1,(ts-last)/1000||1/30);last=ts;step(S,mode==="full"?dt:.5);draw(S,ctx)}
 if(mode!=="off")raf=requestAnimationFrame(frame)}
function update(){
 if(!on()){cancelAnimationFrame(raf);raf=0;return}
 const p=params(),res=Math.min(1,1600/innerWidth),s2=JSON.stringify([Math.round(innerWidth*res),Math.round(innerHeight*res),p.tod,p.cond,Math.round(p.intensity*4),Math.round(p.wind/10),Math.round(p.sunFrac*20),Math.round(p.nightFrac*20)]);
 if(!S||s2!==sig)build();
 if(!raf)raf=requestAnimationFrame(frame)}
async function loadWeather(){try{const r=await fetch("/dash/weather");if(r.ok){W=await r.json();update()}}catch(e){}}
addEventListener("resize",()=>{clearTimeout(build.t);build.t=setTimeout(()=>{S=null;update()},250)});
document.addEventListener("visibilitychange",update);
new MutationObserver(update).observe(document.body,{attributes:true,attributeFilter:["class"]});
setInterval(update,60000);setInterval(loadWeather,600000);
window.Scene={update,get params(){return S&&S.p}};
update();loadWeather();
})();
