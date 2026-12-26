// The dashboard's sky background: sun, moon (real phase/size/position), clouds, stars and weather, on one
// full-screen canvas (#sky). Replaces the old CSS-gradient backdrop (kept: Karu's glow/shadow staging in
// dashx.js, which has nothing to do with the sky). Nothing here calls an external API -- the server already
// fetches and caches Open-Meteo (see /dash/weather, api.py); this file only computes astronomy locally (a
// from-scratch, SunCalc-style implementation of the standard low-precision solar/lunar formulas -- no library)
// and draws.
//
// Debug / preview (no waiting for the real time or weather):
//   ?sky=day|night            forces the sun high above/below the horizon
//   ?cloud=0-100              forces cloud cover %
//   ?moon=new|crescent|half|gibbous|full, or a number 0-1   forces the moon's phase directly
//   ?time=HH:MM               forces the clock (the home time zone) used for all astronomy
//   ?weather=clear|rain|snow|fog|storm        forces the weather effect ("thunder" also accepted)
//   ?demo=cycle               plays a full day (dawn/noon/sunset/night/back) in about 60 real seconds, looping
//   ?skydebug=1               a small on-screen readout: cloud %, sun altitude, moon phase/illumination, stage
(()=>{
"use strict";

// ================= astronomy: sun/moon position, times, phase (public low-precision formulas) =================
// The same standard algorithm every "SunCalc-style" library uses (ultimately from Jean Meeus, "Astronomical
// Algorithms"): written here directly from the formulas, not copied from any particular library's source.
const Astro=(()=>{
 const rad=Math.PI/180, J1970=2440588, J2000=2451545, J0=0.0009, e=rad*23.4397;
 const toJulian=date=>date.valueOf()/86400000-0.5+J1970;
 const toDays=date=>toJulian(date)-J2000;
 const fromJulian=j=>new Date((j+0.5-J1970)*86400000);
 const rightAscension=(l,b)=>Math.atan2(Math.sin(l)*Math.cos(e)-Math.tan(b)*Math.sin(e),Math.cos(l));
 const declination=(l,b)=>Math.asin(Math.sin(b)*Math.cos(e)+Math.cos(b)*Math.sin(e)*Math.sin(l));
 const azimuth=(H,phi,dec)=>Math.atan2(Math.sin(H),Math.cos(H)*Math.sin(phi)-Math.tan(dec)*Math.cos(phi));
 const altitude=(H,phi,dec)=>Math.asin(Math.sin(phi)*Math.sin(dec)+Math.cos(phi)*Math.cos(dec)*Math.cos(H));
 const siderealTime=(d,lw)=>rad*(280.16+360.9856235*d)-lw;
 const astroRefraction=h=>{if(h<0)h=0;return 0.0002967/Math.tan(h+0.00312536/(h+0.08901179))};
 const solarMeanAnomaly=d=>rad*(357.5291+0.98560028*d);
 const eclipticLongitude=M=>{const C=rad*(1.9148*Math.sin(M)+0.02*Math.sin(2*M)+0.0003*Math.sin(3*M)),P=rad*102.9372;return M+C+P+Math.PI};
 const sunCoords=d=>{const M=solarMeanAnomaly(d),L=eclipticLongitude(M);return {dec:declination(L,0),ra:rightAscension(L,0)}};

 function sunPosition(date,lat,lng){
  const lw=rad*-lng,phi=rad*lat,d=toDays(date),c=sunCoords(d),H=siderealTime(d,lw)-c.ra;
  return {azimuth:azimuth(H,phi,c.dec),altitude:altitude(H,phi,c.dec)}}

 const julianCycle=(d,lw)=>Math.round(d-J0-lw/(2*Math.PI));
 const approxTransit=(Ht,lw,n)=>J0+(Ht+lw)/(2*Math.PI)+n;
 const solarTransitJ=(ds,M,L)=>J2000+ds+0.0053*Math.sin(M)-0.0069*Math.sin(2*L);
 const hourAngle=(h,phi,d)=>Math.acos((Math.sin(h)-Math.sin(phi)*Math.sin(d))/(Math.cos(phi)*Math.cos(d)));
 const observerAngle=elevation=>-2.076*Math.sqrt(elevation)/60;
 function getSetJ(h,lw,phi,dec,n,M,L){const w=hourAngle(h,phi,dec),a=approxTransit(w,lw,n);return solarTransitJ(a,M,L)}
 const TIMES=[[-0.833,"sunrise","sunset"],[-0.3,"sunriseEnd","sunsetStart"],[-6,"dawn","dusk"],
   [-12,"nauticalDawn","nauticalDusk"],[-18,"nightEnd","night"],[6,"goldenHourEnd","goldenHour"]];
 function sunTimes(date,lat,lng,height){
  height=height||0;
  const lw=rad*-lng,phi=rad*lat,dh=observerAngle(height),d=toDays(date),n=julianCycle(d,lw),ds=approxTransit(0,lw,n);
  const M=solarMeanAnomaly(ds),L=eclipticLongitude(M),dec=declination(L,0),Jnoon=solarTransitJ(ds,M,L);
  const out={solarNoon:fromJulian(Jnoon),nadir:fromJulian(Jnoon-0.5)};
  for(const [angle,riseName,setName] of TIMES){
   const h=rad*(angle+dh),Jset=getSetJ(h,lw,phi,dec,n,M,L),Jrise=Jnoon-(Jset-Jnoon);
   out[riseName]=fromJulian(Jrise);out[setName]=fromJulian(Jset)}
  return out}

 function moonCoords(d){
  const L=rad*(218.316+13.176396*d),M=rad*(134.963+13.064993*d),F=rad*(93.272+13.229350*d);
  const l=L+rad*6.289*Math.sin(M),b=rad*5.128*Math.sin(F),dist=385001-20905*Math.cos(M);
  return {ra:rightAscension(l,b),dec:declination(l,b),dist}}
 function moonPosition(date,lat,lng){
  const lw=rad*-lng,phi=rad*lat,d=toDays(date),c=moonCoords(d),H=siderealTime(d,lw)-c.ra;
  let h=altitude(H,phi,c.dec);
  const pa=Math.atan2(Math.sin(H),Math.tan(phi)*Math.cos(c.dec)-Math.sin(c.dec)*Math.cos(H));
  h=h+astroRefraction(h);
  return {azimuth:azimuth(H,phi,c.dec),altitude:h,distance:c.dist,parallacticAngle:pa}}
 function moonIllumination(date){
  const d=toDays(date),s=sunCoords(d),m=moonCoords(d),sdist=149598000;
  const phi=Math.acos(Math.sin(s.dec)*Math.sin(m.dec)+Math.cos(s.dec)*Math.cos(m.dec)*Math.cos(s.ra-m.ra));
  const inc=Math.atan2(sdist*Math.sin(phi),m.dist-sdist*Math.cos(phi));
  const angle=Math.atan2(Math.cos(s.dec)*Math.sin(s.ra-m.ra),Math.sin(s.dec)*Math.cos(m.dec)-Math.cos(s.dec)*Math.sin(m.dec)*Math.cos(s.ra-m.ra));
  return {fraction:(1+Math.cos(inc))/2,phase:0.5+0.5*inc*(angle<0?-1:1)/Math.PI,angle}}

 // ---- next full moon: Meeus's periodic-terms formula (Astronomical Algorithms ch.49), not the cruder "mean
 // synodic month" approximation -- accurate to a few minutes. k must land on an integer+0.5 (that selects the
 // FULL phase; whole integers are new moons in this formula's convention).
 const mod360=d=>{d=d%360;return d<0?d+360:d};
 function fullMoonJDE(k){
  const T=k/1236.85, T2=T*T, T3=T2*T, T4=T3*T;
  const JDE0=2451550.09766+29.530588861*k+0.00015437*T2-0.000000150*T3+0.00000000073*T4;
  const E=1-0.002516*T-0.0000074*T2;
  const M =rad*mod360(2.5534+29.10535669*k-0.0000218*T2-0.00000011*T3);
  const Mp=rad*mod360(201.5643+385.81693528*k+0.0107582*T2+0.00001238*T3-0.000000058*T4);
  const F =rad*mod360(160.7108+390.67050284*k-0.0016118*T2-0.00000227*T3+0.000000011*T4);
  const Om=rad*mod360(124.7746-1.56375588*k+0.0020672*T2+0.00000215*T3);
  const A=[299.77+0.107408*k-0.009173*T2,251.88+0.016321*k,251.83+26.651886*k,349.42+36.412478*k,
    84.66+18.206239*k,141.74+53.303771*k,207.14+2.453732*k,154.84+7.306860*k,34.52+27.261239*k,
    207.19+0.121824*k,291.34+1.844379*k,161.72+24.198154*k,239.56+25.513099*k,331.55+3.592518*k
   ].map(deg=>rad*mod360(deg));
  let corr=
    -0.40720*Math.sin(Mp) +0.17241*E*Math.sin(M)     +0.01608*Math.sin(2*Mp)   +0.01039*Math.sin(2*F)
    +0.00739*E*Math.sin(Mp-M) -0.00514*E*Math.sin(Mp+M) +0.00208*E*E*Math.sin(2*M) -0.00111*Math.sin(Mp-2*F)
    -0.00057*Math.sin(Mp+2*F) +0.00056*E*Math.sin(2*Mp+M) -0.00042*Math.sin(3*Mp) +0.00042*E*Math.sin(M+2*F)
    +0.00038*E*Math.sin(M-2*F) -0.00024*E*Math.sin(2*Mp-M) -0.00017*Math.sin(Om) -0.00007*Math.sin(Mp+2*M)
    +0.00004*Math.sin(2*Mp-2*F) +0.00004*Math.sin(3*M) +0.00003*Math.sin(Mp+M-2*F) +0.00003*Math.sin(2*Mp+2*F)
    -0.00003*Math.sin(Mp+M+2*F) +0.00003*Math.sin(Mp-M+2*F) -0.00002*Math.sin(Mp-M-2*F) -0.00002*Math.sin(3*Mp+M)
    +0.00002*Math.sin(4*Mp);
  corr+=0.000325*Math.sin(A[0])+0.000165*Math.sin(A[1])+0.000164*Math.sin(A[2])+0.000126*Math.sin(A[3])
   +0.000110*Math.sin(A[4])+0.000062*Math.sin(A[5])+0.000060*Math.sin(A[6])+0.000056*Math.sin(A[7])
   +0.000047*Math.sin(A[8])+0.000042*Math.sin(A[9])+0.000040*Math.sin(A[10])+0.000037*Math.sin(A[11])
   +0.000035*Math.sin(A[12])+0.000023*Math.sin(A[13]);
  return JDE0+corr;
 }
 function nextFullMoon(fromDate){
  const start=Date.UTC(fromDate.getUTCFullYear(),0,1), end=Date.UTC(fromDate.getUTCFullYear()+1,0,1);
  const yearFrac=fromDate.getUTCFullYear()+(fromDate.getTime()-start)/(end-start);
  const kInt=Math.floor((yearFrac-2000)*12.3685)-2;
  for(let i=0;i<6;i++){
   const d=fromJulian(fullMoonJDE(kInt+i+0.5));
   if(d.getTime()>fromDate.getTime())return d;
  }
  return null;
 }

 return {rad, toDays, sunPosition, sunTimes, moonPosition, moonIllumination, nextFullMoon};
})();
window.SkyAstro=Astro;   // exposed for tests (JavaScriptCore) and the ?skydebug readout

// ================= weather code -> effect intensities =================
// Open-Meteo's WMO weather_code -> {rain, snow, fog, thunder} 0-1. Cloud cover itself comes straight from the
// API's own cloud_cover % (more accurate than guessing it from the code), this table is just for precipitation.
function wxFromCode(c){
 if(c==null)return {rain:0,snow:0,fog:0,thunder:0};
 if(c<=48)return {rain:0,snow:0,fog:c>=45?0.6:0,thunder:0};
 if(c<=57)return {rain:0.3,snow:0,fog:0,thunder:0};
 if(c<=67)return {rain:c>=65?1:0.6,snow:0,fog:0,thunder:0};
 if(c<=77)return {rain:0,snow:0.6,fog:0,thunder:0};
 if(c<=82)return {rain:c>=81?0.9:0.6,snow:0,fog:0,thunder:0};
 if(c<=86)return {rain:0,snow:0.8,fog:0,thunder:0};
 if(c>=95)return {rain:0.7,snow:0,fog:0,thunder:1};
 return {rain:0,snow:0,fog:0,thunder:0}}

// ================= small colour / math helpers =================
function mulberry32(a){return function(){a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
const hex=h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16));
const mix=(a,b,t)=>"#"+hex(a).map((x,i)=>Math.round(x+(hex(b)[i]-x)*Math.max(0,Math.min(1,t))).toString(16).padStart(2,"0")).join("");
const rgba=(h,a)=>`rgba(${hex(h).join(",")},${Math.max(0,Math.min(1,a)).toFixed(3)})`;
const lerp=(a,b,t)=>a+(b-a)*Math.max(0,Math.min(1,t));
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
// piecewise-linear interpolation across sorted [x, ...values] control points
function piecewise(points,x){
 if(x<=points[0][0])return points[0];
 if(x>=points[points.length-1][0])return points[points.length-1];
 for(let i=0;i<points.length-1;i++){
  const [x0,...v0]=points[i],[x1,...v1]=points[i+1];
  if(x>=x0&&x<=x1){const t=(x-x0)/(x1-x0);
   return [x,...v0.map((v,k)=>typeof v==="string"?mix(v,v1[k],t):lerp(v,v1[k],t))]}}
 return points[points.length-1]}

// sky colour/light control points, by sun altitude in degrees: [altDeg, top, mid, horizon, glowColor, glowIntensity, starVisibility]
const SKY_KEYS=[
 [-90,"#03050c","#060a16","#0a0f20","#8fa6ef",0.10,1.0],
 [-18,"#04070f","#08101f","#0f1830","#9fb6ff",0.14,1.0],
 [-12,"#0a1020","#161f3a","#262f52","#b7c3ff",0.20,0.75],
 [-6, "#141a36","#423353","#a9654f","#ffab85",0.42,0.30],
 [-0.833,"#1d2c50","#6a4d64","#e2875f","#ffb37a",0.58,0.04],
 [6,  "#2d5580","#4f7da4","#e9b685","#fff1c8",0.42,0],
 [20, "#163c66","#24578a","#4d82ad",'#fff1d0',0.32,0],
 [55, "#0e2f5a","#1c4c7e","#3f74a0","#fff6e6",0.26,0],
];
function skyColours(altDeg){
 const [,top,mid,hz,glowC,glowI,starV]=piecewise(SKY_KEYS,altDeg);
 return {top,mid,hz,glowC,glowI:+glowI,starV:+starV};
}
// how much of the star field actually shows: starV (0-1, from sky colour/darkness) scaled down by cloud cover
// (0-1) -- heavy cloud hides stars even on a moonless night, a few light clouds barely dim them.
function starDensity(starV,cloud){return clamp(starV,0,1)*(1-clamp(cloud,0,1))}
window.SkyWx=wxFromCode;window.SkyColours=skyColours;window.SkyStarDensity=starDensity;   // exposed for tests, alongside window.SkyAstro

// ================= moon phase shape (the standard terminator-ellipse construction) =================
// phase: 0=new, 0.25=first quarter, 0.5=full, 0.75=last quarter (illumination cycle, not the "fraction" number).
// The pure geometry is its own function (no canvas needed) so it can be unit-tested directly: rightLit says
// which half is the base lit hemisphere, k is the terminator ellipse's horizontal radius as a fraction of r
// (1 = a full circle, coinciding with the edge; 0 = a straight line, a half moon), and crescent says whether
// that ellipse CUTS INTO the lit half (crescent) or ADDS to it (gibbous).
function moonPhaseGeometry(phase){
 return {rightLit:phase<0.5, k:Math.abs(Math.cos(phase*2*Math.PI)), crescent:phase<0.25||phase>0.75};
}
window.SkyMoonGeometry=moonPhaseGeometry;
// angleRad: the bright limb's angle (from Astro.moonIllumination), used to orient the terminator correctly.
// Draws ONLY the lit part -- never a full sphere, never the dark side: the "lune" between the half-disc and
// the terminator ellipse is built by ADDING the ellipse (gibbous: it bulges the lit area past half) or
// SUBTRACTING it (crescent: it eats into the lit half), starting from full transparency. Everywhere outside
// that lit shape is left untouched (so the sky shows straight through -- no circle is ever drawn for "dark").
// a few fixed "crater" accent spots (relative x,y,r as a fraction of the moon's radius) -- flat colour only,
// clipped to the already-lit shape via source-atop so they never spill onto the dark/invisible side.
const MOON_CRATERS=[[0.16,-0.24,0.16],[-0.30,0.10,0.12],[0.08,0.40,0.10],[-0.05,-0.42,0.09]];
function drawMoonDisc(ctx,cx,cy,r,phase,angleRad,litColor,craterColor){
 const {rightLit,k,crescent}=moonPhaseGeometry(phase);
 ctx.save();ctx.translate(cx,cy);ctx.rotate(-angleRad+Math.PI/2);
 ctx.save();ctx.beginPath();
 if(rightLit)ctx.rect(0,-r-0.5,r+0.5,2*r+1);else ctx.rect(-r-0.5,-r-0.5,r+0.5,2*r+1);
 ctx.clip();ctx.fillStyle=litColor;ctx.beginPath();ctx.arc(0,0,r,0,2*Math.PI);ctx.fill();ctx.restore();
 if(k>0.003){
  ctx.globalCompositeOperation=crescent?"destination-out":"source-over";
  ctx.fillStyle=crescent?"#000":litColor;
  ctx.beginPath();ctx.ellipse(0,0,r*k,r,0,0,2*Math.PI);ctx.fill();
  ctx.globalCompositeOperation="source-over";
 }
 if(craterColor){
  ctx.globalCompositeOperation="source-atop";
  ctx.fillStyle=craterColor;
  for(const [rx,ry,rr] of MOON_CRATERS){ctx.beginPath();ctx.arc(rx*r,ry*r,rr*r,0,2*Math.PI);ctx.fill()}
  ctx.globalCompositeOperation="source-over";
 }
 ctx.restore();
}

// ================= cloud sprites: pre-rendered flat cartoon puff clusters, reused every frame via drawImage ===
// Flat, no gradients, no blur, no filters (an earlier version used a canvas `filter` here for the far/mid
// layers, which showed up as a faint visible rectangle -- the sprite's whole bounding box -- behind Karu;
// that's why there's no `ctx.filter` anywhere in this file now). Each cloud is TWO flat silhouettes of the same
// puff cluster: a slightly larger/lower one in the shaded tone, and a slightly smaller/higher one in the lit
// tone on top, so a thin rim of the shaded tone shows along the bottom and in the valleys between puffs -- the
// classic two-tone flat-cartoon-cloud look. Built once per (shape, palette) pair; a cloud instance just
// drawImage()s the result.
function cloudPuffs(rnd,nPuffs){
 const baseR=46;
 const puffs=[];
 let cursor=0;
 for(let i=0;i<nPuffs;i++){
  const r=baseR*(0.55+rnd()*0.65);
  const x=cursor+r*0.68, y=-r*0.3+rnd()*r*0.4-((i===0||i===nPuffs-1)?r*0.1:0);
  puffs.push({x,y,r});
  cursor+=r*1.05;
 }
 return puffs;
}
// same solid colour, drawn as separate overlapping circle fills (not one unioned path) -- at the overlaps the
// anti-aliased edge of one circle lands on the solid interior of its same-coloured neighbour, so there is no
// seam, without depending on canvas fill-rule/winding behaviour to merge the shapes.
function paintCloudSilhouette(ctx,puffs,baseY,ox,oy,color,yOff,rScale){
 ctx.fillStyle=color;
 for(const p of puffs){
  const r=p.r*rScale, cx0=p.x+ox, cy0=p.y+oy+yOff;
  ctx.beginPath();ctx.arc(cx0,cy0,r,0,2*Math.PI);ctx.fill();
 }
 const first=puffs[0],last=puffs[puffs.length-1];
 const left=first.x+ox-first.r*0.75, right=last.x+ox+last.r*0.75;
 ctx.beginPath();ctx.rect(left,baseY+oy-8+yOff,right-left,20);ctx.fill();
}
function buildSpriteFromPuffs(puffs,topColor,bottomColor){
 const pad=14;
 let minX=0,maxX=0,minY=0,maxY=0;
 for(const p of puffs){minX=Math.min(minX,p.x-p.r*0.8);maxX=Math.max(maxX,p.x+p.r*0.8);minY=Math.min(minY,p.y-p.r);maxY=Math.max(maxY,p.y+p.r*0.4)}
 maxY=Math.max(maxY,8);
 const w=Math.ceil(maxX-minX+pad*2), h=Math.ceil(maxY-minY+pad*2);
 const off=document.createElement("canvas");off.width=w;off.height=h;
 const octx=off.getContext("2d");
 const ox=-minX+pad, oy=-minY+pad;
 paintCloudSilhouette(octx,puffs,maxY-6,ox,oy,bottomColor,3,1.0);
 paintCloudSilhouette(octx,puffs,maxY-6,ox,oy,topColor,0,0.92);
 return {canvas:off,w,h};
}
// one shape set, reused (recoloured) across every palette below -- same silhouettes day and night, just retinted.
const CLOUD_SHAPE_NS=[3,4,5,4,5,6,4,5];
const CLOUD_PALETTES={
 day:    {top:"#ffffff", bottom:"#cfe3f7"},
 sunset: {top:"#ffe1bd", bottom:"#e8926e"},
 night:  {top:"#aab7d6", bottom:"#4d5a80"},
 rain:   {top:"#c9ced8", bottom:"#848d9c"},
};
function buildCloudSpriteSets(){
 const seed=mulberry32(20261017);
 const shapes=CLOUD_SHAPE_NS.map(n=>cloudPuffs(seed,n));
 const sets={};
 for(const name of Object.keys(CLOUD_PALETTES)){
  const pal=CLOUD_PALETTES[name];
  sets[name]=shapes.map(puffs=>buildSpriteFromPuffs(puffs,pal.top,pal.bottom));
 }
 return sets;
}

// ================= the renderer =================
const Sky=(()=>{
 const cv=document.getElementById("sky");if(!cv)return null;
 const cx=cv.getContext("2d",{alpha:false});
 const gv=k=>{try{return localStorage[k]||""}catch(e){return""}};
 const URLP={};location.search.slice(1).split("&").forEach(kv=>{const i=kv.indexOf("=");if(i>0)URLP[decodeURIComponent(kv.slice(0,i))]=decodeURIComponent(kv.slice(i+1))});
 const reducedMotion=window.matchMedia&&matchMedia("(prefers-reduced-motion: reduce)").matches;
 const debugOn=URLP.skydebug==="1";

 // ---- location: Home Assistant's zone.home (same source the map already uses: /dash/people), falling back
 // to the place in config.json until that loads or if Home Assistant is unreachable.
 const HOME=window.KARU_HOME||{};
 let LAT=HOME.lat||0, LON=HOME.lon||0;
 (async()=>{try{const r=await fetch("/dash/people",{headers:{"X-Token":gv("tok")}});const j=await r.json();
  if(j&&j.home&&typeof j.home.lat==="number"){LAT=j.home.lat;LON=j.home.lon}}catch(e){}})();

 // ---- the clock: the home time zone, or ?time=HH:MM to preview a time (the astronomy is otherwise always real);
 // ?demo=cycle instead sweeps all 24 hours in about 60 real seconds, looping, to see every state without waiting.
 const tf=new Intl.DateTimeFormat("en-GB",{timeZone:HOME.tz,hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false,year:"numeric",month:"2-digit",day:"2-digit"});
 const forcedTime=URLP.time&&/^\d{1,2}:\d{2}$/.test(URLP.time)?URLP.time.split(":").map(Number):null;
 const demoCycle=URLP.demo==="cycle";
 const demoStartedAt=performance.now();
 function clockNow(){
  const p={};tf.formatToParts(new Date()).forEach(x=>p[x.type]=x.value);
  const d=new Date(Date.UTC(+p.year,+p.month-1,+p.day,0,0,0));
  if(demoCycle){
   const minutesIntoDay=((performance.now()-demoStartedAt)/60000*1440)%1440;   // 24h compressed into 60s
   d.setUTCHours(0,Math.round(minutesIntoDay),0,0);
  }else if(forcedTime)d.setUTCHours(forcedTime[0]-4,forcedTime[1],0,0);
  else d.setUTCHours(+p.hour-4,+p.minute,+p.second,0);
  return d}

 // ---- weather: /dash/weather (refreshed every 10 min), or ?cloud=/?weather= to force it
 const forcedCloud=URLP.cloud!=null&&URLP.cloud!==""?clamp(+URLP.cloud,0,100):null;
 const forcedWx=URLP.weather==="thunder"?"storm":URLP.weather||null;   // "thunder" accepted as an alias of "storm"
 let wxRaw={cloud:0.15,rain:0,snow:0,fog:0,thunder:0,windSpeed:0,windDir:0};
 async function loadWx(){
  try{
   const j=await (await fetch("/dash/weather")).json();
   const c=(j&&j.current)||{};
   const eff=wxFromCode(typeof c.weather_code==="number"?c.weather_code:null);
   wxRaw={cloud:typeof c.cloud_cover==="number"?c.cloud_cover/100:wxRaw.cloud, ...eff,
          windSpeed:typeof c.wind_speed_10m==="number"?c.wind_speed_10m:0, windDir:typeof c.wind_direction_10m==="number"?c.wind_direction_10m:0};
  }catch(e){ /* keep the last good reading; a fetch failure never blanks the sky */ }
 }
 function effectiveWx(){
  const w={...wxRaw};
  if(forcedCloud!=null)w.cloud=forcedCloud/100;
  if(forcedWx){
   w.rain=forcedWx==="rain"?0.8:0; w.snow=forcedWx==="snow"?0.8:0;
   w.fog=forcedWx==="fog"?0.7:0; w.thunder=forcedWx==="storm"?1:0;
   if(forcedWx==="rain"||forcedWx==="storm")w.cloud=Math.max(w.cloud,0.85);
   if(forcedWx==="snow")w.cloud=Math.max(w.cloud,0.8);
   if(forcedWx==="clear"&&forcedCloud==null)w.cloud=0.05;
  }
  return w}

 // ---- overrides: ?moon=new|crescent|half|gibbous|full or a number 0-1 (the phase directly), ?sky=day|night,
 // ?fullmoon=1 (preview the full-moon look -- green rings, and the countdown badge reads "Full moon now")
 const MOON_NAMED={new:0,crescent:0.125,half:0.25,gibbous:0.375,full:0.5};
 const forcedFullMoon=URLP.fullmoon==="1";
 let forcedMoon=null;
 if(forcedFullMoon){forcedMoon={phase:0.5,fraction:0.999}}
 else if(URLP.moon!=null){
  if(URLP.moon in MOON_NAMED){const phase=MOON_NAMED[URLP.moon];forcedMoon={phase,fraction:phase===0?0.01:(1+Math.cos((phase-0.5)*2*Math.PI))/2*0.99+0.005}}
  else if(!isNaN(+URLP.moon)){const phase=clamp(+URLP.moon,0,1);forcedMoon={phase,fraction:(1-Math.cos(phase*2*Math.PI))/2}}
 }
 const forcedSkyAlt=URLP.sky==="day"?55:URLP.sky==="night"?-40:null;

 // ---- settings: reuse the existing bgMode/fxMode body classes (dashx.js wires the ⚙︎ buttons to these) ----
 function bgMode(){const b=document.body;return b.classList.contains("bg-off")||b.classList.contains("bg-aurora")||b.classList.contains("bg-weather")?"off":b.classList.contains("bg-static")?"static":"auto"}
 function fxMode(){const b=document.body;return b.classList.contains("fx-off")?"off":b.classList.contains("fx-light")?"light":"full"}
 function animated(){return bgMode()==="auto"&&fxMode()==="full"&&!reducedMotion&&!document.hidden&&!(window.DASH&&window.DASH.mode==="sleep")}

 // ---- canvas sizing (CSS pixels 1:1 -- no devicePixelRatio scaling: this is a soft background, not text) ----
 function resize(){cv.width=innerWidth;cv.height=innerHeight}
 addEventListener("resize",resize);resize();

 // ---- placement: a "sky band" measured from the REAL on-screen rectangles of the top bar (clock/date/control
 // chips), Karu's panel and the chat panel -- not a guessed layout. The band is the gap between the top bar
 // and Karu's panel, spanning the full width up to the chat panel's left edge (the open space "above Karu's
 // ears and beside it"); sun/moon are placed on a shallow arc within it, then nudged off any keep-out rectangle
 // they still overlap (a safety net -- the band is built to avoid them by construction, but a very short/narrow
 // viewport, or the stacked single-column mobile layout, can leave little room). Recomputed on resize and every
 // second (also catches the chat panel opening/closing without a dedicated observer), plus HORIZON_FRAC which
 // only governs the background's ground-tint and the clouds' vertical layering, unrelated to this band.
 const HORIZON_FRAC=0.78;
 function rectFrom(el,pad){
  if(!el)return null;
  const r=el.getBoundingClientRect();
  if(r.width<4||r.height<4)return null;
  return {left:r.left-pad,right:r.right+pad,top:r.top-pad,bottom:r.bottom+pad};
 }
 // #foxpanel spans its whole column top-to-bottom, flush against the top bar (its CSS grid-row runs the full
 // content height) -- so its own bounding rect leaves no gap at all "above Karu". The character art itself
 // only occupies roughly the lower two-thirds of that box, so only that lower portion is a real keep-out; the
 // rest is open sky (the panel's own background is transparent) even though it's inside the panel's DOM box.
 function foxKeepout(pad){
  const el=document.getElementById("foxpanel");
  if(!el)return null;
  const r=el.getBoundingClientRect();
  if(r.width<4||r.height<4)return null;
  return {left:r.left-pad,right:r.right+pad,top:r.top+r.height*0.32-pad,bottom:r.bottom+pad};
 }
 function computeStage(){
  const vw=innerWidth, vh=innerHeight, margin=16;
  const top=rectFrom(document.getElementById("top"),10);
  const fox=foxKeepout(10);
  const chat=rectFrom(document.getElementById("chatpanel"),10);
  const zones=[top,fox,chat].filter(Boolean);
  let bandTop=(top?top.bottom:0)+margin, bandBottom=(fox?fox.top:vh)-margin;
  if(bandBottom-bandTop<70){   // not enough room (e.g. a scrolled mobile view) -- fall back to a plain top strip
   bandTop=(top?top.bottom:0)+margin;
   bandBottom=Math.min(vh-margin,bandTop+Math.max(150,vh*0.22));
  }
  const bandLeft=margin;
  let bandRight=(chat?chat.left:vw)-margin;
  if(bandRight-bandLeft<180)bandRight=Math.min(vw-margin,bandLeft+220);
  return {x:bandLeft, y:bandTop, w:Math.max(180,bandRight-bandLeft), h:Math.max(60,bandBottom-bandTop), zones};
 }
 let stage=computeStage();
 addEventListener("resize",()=>{stage=computeStage()});
 setInterval(()=>{stage=computeStage()},1000);

 function circleRectOverlap(x,y,r,z){
  const cx0=clamp(x,z.left,z.right), cy0=clamp(y,z.top,z.bottom);
  const dx=x-cx0, dy=y-cy0;
  return dx*dx+dy*dy<r*r;
 }
 function avoidZones(x,y,r,band){
  for(let iter=0;iter<5;iter++){
   let moved=false;
   for(const z of band.zones){
    if(circleRectOverlap(x,y,r,z)){
     if(y-r-2>band.y){y=Math.max(band.y+r,z.top-r-2)}
     else{x=(x<(z.left+z.right)/2)?Math.max(band.x+r,z.left-r-2):Math.min(band.x+band.w-r,z.right+r+2)}
     moved=true;
    }
   }
   if(!moved)break;
  }
  return {x:clamp(x,band.x+r,band.x+band.w-r), y:clamp(y,band.y+r,band.y+band.h-r)};
 }
 // azimuth here is Astro's own convention: 0 = due south (solar/lunar transit), negative = east of south,
 // positive = west of south -- so mapping it straight across the band already gives "east on the left, west on
 // the right", with local noon/transit naturally falling in the middle. The altitude maps to y across the
 // band's own (usually short) height -- a "shallow arc", not a full vertical sweep.
 const ARC_SPAN_DEG=112;
 function stagePos(azRad,altRad,radius){
  const band=stage;
  const azDeg=azRad*180/Math.PI;
  const t=clamp((azDeg+ARC_SPAN_DEG)/(2*ARC_SPAN_DEG),0,1);
  const usableW=Math.max(1,band.w-radius*2);
  const x=band.x+radius+t*usableW;
  const altDeg=clamp(altRad*180/Math.PI,0,90);
  const usableH=Math.max(1,band.h-radius*2);
  const y=band.y+band.h-radius-(altDeg/90)*usableH;
  return avoidZones(x,y,radius,band);
 }

 // ---- seeded, stable particle fields ----
 const rnd=mulberry32(20261017);
 // stars: mostly plain dots plus a minority of actual flat 4- and 5-point star shapes, varied size/tint/twinkle
 const STAR_TINTS=["#ffffff","#fdf6d8","#eaf1ff","#fff3c4"];
 const STAR_N=420, stars=Array.from({length:STAR_N},()=>{
  const roll=rnd(), shape=roll<0.62?"dot":roll<0.81?"star4":"star5";
  return {x:rnd(),y:rnd()*0.86,r:shape==="dot"?(rnd()<0.7?rnd()*0.7+0.5:rnd()*1.3+1.1):(rnd()*2.2+1.8),
   ph:rnd()*6.283,sp:0.5+rnd()*1.7,tint:STAR_TINTS[(rnd()*STAR_TINTS.length)|0],baseA:0.45+rnd()*0.55,shape,rot:rnd()*6.283};
 });
 // a faint Milky Way band: a few flat, low-alpha elongated patches along one diagonal (their overlap, not any
 // gradient, is what gives the band its soft look), drawn once the sky is dark enough
 const MILKY_BAND=Array.from({length:14},()=>({t:rnd(),off:(rnd()-0.5)*0.09,r:0.05+rnd()*0.07}));
 let shooting=null,nextShootAt=performance.now()+8000+rnd()*20000;

 // cloud sprites: flat two-tone shapes, pre-rendered once per (shape, palette) pair and reused for every instance
 const cloudSpriteSets=buildCloudSpriteSets();
 const CLOUD_LAYERS=[
  {count:9, y:[0.04,0.26], scale:[0.55,0.85], speedPx:4,  alpha:0.6},    // far: smaller, slower
  {count:9, y:[0.14,0.40], scale:[0.85,1.25], speedPx:9,  alpha:0.82},   // mid
  {count:7, y:[0.26,0.56], scale:[1.2,1.8],   speedPx:15, alpha:0.95},   // near: bigger, faster, clearest
 ];
 const clouds=CLOUD_LAYERS.map((layer,li)=>Array.from({length:layer.count},()=>({
  x:rnd(), y:lerp(layer.y[0],layer.y[1],rnd()), scale:lerp(layer.scale[0],layer.scale[1],rnd()),
  shapeIdx:(rnd()*CLOUD_SHAPE_NS.length)|0, layer:li, minCover:rnd()*0.82, bob:rnd()*6.283})));
 function cloudPaletteName(){
  if(disp.rain>0.25||disp.snow>0.25)return "rain";
  const altDeg=S?S.sun.altitude*180/Math.PI:0;
  if(altDeg<-8)return "night";
  if(altDeg<12)return "sunset";
  return "day";
 }
 let drops=[],flakes=[];
 let lightningUntil=0,nextLightningAt=0,boltPts=null;

 // ---- smoothed display values (avoid any sudden jump when weather refreshes or a debug param changes) ----
 const disp={cloud:0.15,rain:0,snow:0,fog:0,thunder:0};
 function approach(cur,target,rate){return cur+(target-cur)*rate}

 // ---- slow state (astronomy + weather), refreshed about once a second (every frame in ?demo=cycle) ----
 let S=null;
 function updateState(){
  const d=clockNow();
  let sun=Astro.sunPosition(d,LAT,LON), moon=Astro.moonPosition(d,LAT,LON);
  let illum=forcedMoon||Astro.moonIllumination(d);
  if(forcedSkyAlt!=null)sun={...sun,altitude:Astro.rad*forcedSkyAlt};
  const w=effectiveWx();
  const rate=demoCycle?0.35:0.08;
  disp.cloud=approach(disp.cloud,w.cloud,rate);disp.rain=approach(disp.rain,w.rain,rate);
  disp.snow=approach(disp.snow,w.snow,rate);disp.fog=approach(disp.fog,w.fog,rate);disp.thunder=approach(disp.thunder,w.thunder,rate);
  S={sun,moon,illum,wind:w,t:d};
 }

 // ---- sun: colour warms up near the horizon, whitens high up ----
 const SUN_TINTS=[[-2,"#ff6a3d"],[0,"#ff8a4d"],[4,"#ffb15e"],[12,"#ffd27a"],[30,"#fff0c0"],[60,"#fff8e8"]];
 function sunTint(altDeg){
  const pts=SUN_TINTS.map(([a,c])=>[a,c]);
  return piecewise(pts,altDeg)[1];
 }

 function drawSky(w,h){
  const altDeg=S.sun.altitude*180/Math.PI;
  const {top,mid,hz,glowC,glowI,starV}=skyColours(altDeg);
  const cloudGrey=clamp(disp.cloud*0.5+disp.fog*0.3,0,0.75);
  const g=c=>mix(c,"#3b4452",cloudGrey);
  const grad=cx.createLinearGradient(0,0,0,h);
  grad.addColorStop(0,g(top));grad.addColorStop(0.55,g(mid));grad.addColorStop(1,g(hz));
  cx.fillStyle=grad;cx.fillRect(0,0,w,h);
  // a soft, darker ground tint below the horizon line, so the stage itself reads clearly
  const groundY=stage.y+stage.h*HORIZON_FRAC;
  const gg=cx.createLinearGradient(0,groundY,0,h);
  gg.addColorStop(0,rgba(hz,0.5));gg.addColorStop(1,"rgba(4,6,10,0.88)");
  cx.fillStyle=gg;cx.fillRect(0,groundY,w,h-groundY);
  return {starV};
 }

 // a flat, filled star polygon (4- or 5-point) at (x,y) -- used for a minority of stars, the rest are plain dots
 function drawStarShape(x,y,r,points,rot){
  cx.beginPath();
  for(let i=0;i<points*2;i++){
   const rad=i%2===0?r:r*0.42, a=Math.PI/points*i+rot;
   const px=x+Math.cos(a)*rad, py=y+Math.sin(a)*rad;
   if(i===0)cx.moveTo(px,py);else cx.lineTo(px,py);
  }
  cx.closePath();cx.fill();
 }

 function drawStars(w,h,starV){
  const amount=starDensity(starV,disp.cloud);
  if(amount<=0.015)return;
  const t=performance.now()/1000;
  // the Milky Way: flat, low-alpha patches, overlapping -- their overlap (not a gradient) is what reads as a
  // soft band, only once it's reasonably dark and clear
  if(amount>0.4){
   const bandA=clamp((amount-0.4)/0.6,0,1)*0.14;
   cx.save();cx.fillStyle=`rgba(200,206,228,${bandA})`;
   for(const p of MILKY_BAND){
    const bx=p.t*w, by=h*0.08+p.t*h*0.7+p.off*h;
    cx.save();cx.translate(bx,by);cx.rotate(-0.5);cx.scale(2.6,0.55);
    cx.beginPath();cx.arc(0,0,w*p.r,0,2*Math.PI);cx.fill();cx.restore();
   }
   cx.restore();
  }
  for(const s of stars){
   const tw=0.6+0.4*Math.sin(t*s.sp+s.ph);
   cx.globalAlpha=clamp(amount*s.baseA*tw,0,1);
   cx.fillStyle=s.tint;
   const sx=s.x*w, sy=s.y*h*0.86;
   if(s.shape==="dot"){cx.beginPath();cx.arc(sx,sy,s.r,0,2*Math.PI);cx.fill()}
   else drawStarShape(sx,sy,s.r*(0.85+0.15*tw),s.shape==="star4"?4:5,s.rot);
  }
  cx.globalAlpha=1;
  // a rare shooting star
  const now=performance.now();
  if(!shooting&&amount>0.5&&animated()&&now>nextShootAt){
   shooting={x:rnd()*w*0.7+w*0.15,y:rnd()*h*0.2,vx:(220+rnd()*160),vy:90+rnd()*60,t:0,life:0.6};
  }
  if(shooting){
   shooting.t+=1/30;
   const k=shooting.t/shooting.life;
   if(k>=1){shooting=null;nextShootAt=now+15000+rnd()*40000;}
   else{
    const x=shooting.x+shooting.vx*shooting.t,y=shooting.y+shooting.vy*shooting.t;
    const gradL=cx.createLinearGradient(x,y,x-shooting.vx*0.18,y-shooting.vy*0.18);
    gradL.addColorStop(0,`rgba(255,255,255,${(1-k)*0.9})`);gradL.addColorStop(1,"rgba(255,255,255,0)");
    cx.strokeStyle=gradL;cx.lineWidth=2;cx.beginPath();cx.moveTo(x,y);cx.lineTo(x-shooting.vx*0.18,y-shooting.vy*0.18);cx.stroke();
   }
  }
 }

 function sunMoonRadius(){return Math.min(innerWidth,innerHeight)*0.08}   // ~16% diameter of the shorter viewport side

 // flat disc + flat ring + flat rotating rays -- the one deliberately non-flat touch is a soft warm bloom behind
 // it (gradient), strongest near sunrise/sunset and fading by midday, the "warmer glow accent" exception to the
 // otherwise-flat style.
 function drawSun(){
  if(S.sun.altitude<=-0.02)return;
  const altDeg=S.sun.altitude*180/Math.PI;
  const tint=sunTint(altDeg);
  const {glowC}=skyColours(altDeg);
  const r=sunMoonRadius();
  const {x,y}=stagePos(S.sun.azimuth,S.sun.altitude,r);
  const dim=1-clamp(disp.cloud,0,1)*0.7;
  cx.save();cx.globalAlpha=dim;
  const duskBoost=clamp(1-Math.abs(altDeg-4)/26,0,1);
  const bloomA=0.18+0.55*duskBoost;
  const halo=cx.createRadialGradient(x,y,0,x,y,r*3.2);
  halo.addColorStop(0,rgba(glowC,0.42*bloomA));halo.addColorStop(0.5,rgba(glowC,0.16*bloomA));halo.addColorStop(1,rgba(glowC,0));
  cx.fillStyle=halo;cx.beginPath();cx.arc(x,y,r*3.2,0,2*Math.PI);cx.fill();
  const t=performance.now()/14000;
  cx.save();cx.translate(x,y);cx.rotate(t);
  cx.strokeStyle=mix(tint,"#ffffff",0.15);cx.lineWidth=Math.max(3,r*0.16);cx.lineCap="round";
  for(let i=0;i<10;i++){const a=i/10*2*Math.PI;cx.beginPath();cx.moveTo(Math.cos(a)*r*1.18,Math.sin(a)*r*1.18);cx.lineTo(Math.cos(a)*r*1.5,Math.sin(a)*r*1.5);cx.stroke()}
  cx.restore();
  cx.fillStyle=mix(tint,"#ffffff",0.6);cx.beginPath();cx.arc(x,y,r*1.14,0,2*Math.PI);cx.fill();
  cx.fillStyle=tint;cx.beginPath();cx.arc(x,y,r,0,2*Math.PI);cx.fill();
  cx.restore();
 }

 // ---- moon: a small offscreen buffer holds the lit crescent at full opacity, so day-dimming (a single
 // globalAlpha on the final drawImage) never interacts with the destination-out cut used to shape it.
 let moonBuf=null;
 function moonBuffer(r){
  const size=Math.ceil(r*2+8);
  if(!moonBuf||moonBuf.size<size){moonBuf={canvas:document.createElement("canvas"),size};moonBuf.canvas.width=moonBuf.canvas.height=size;moonBuf.ctx=moonBuf.canvas.getContext("2d")}
  return moonBuf;
 }
 // flat cream crescent (paler by day) plus flat darker-cream crater accents; a full moon instead gets 2-3
 // concentric flat GREEN rings (flat strokes, no blur) rather than a soft halo.
 function drawMoon(){
  if(S.moon.altitude<=-0.02)return;
  const r=sunMoonRadius()*0.85;
  const {x,y}=stagePos(S.moon.azimuth,S.moon.altitude,r);
  const altDeg=S.sun.altitude*180/Math.PI;
  const dayness=clamp((altDeg+2)/14,0,1);             // 0 at night/twilight, 1 in full daylight
  const dim=(1-dayness*0.72)*(1-clamp(disp.cloud,0,1)*0.8);
  const frac=S.illum.fraction;
  const litColor=mix("#fff3cf","#ffffff",dayness*0.7);
  cx.save();cx.globalAlpha=dim;
  const ringA=clamp((frac-0.9)/0.1,0,1);
  if(ringA>0.01){
   [[0.55,0],[0.34,0.42],[0.18,0.84]].forEach(([baseA,extra])=>{
    cx.strokeStyle=`rgba(140,230,160,${baseA*ringA})`;cx.lineWidth=Math.max(2,r*0.16);
    cx.beginPath();cx.arc(x,y,r*(1.35+extra),0,2*Math.PI);cx.stroke();
   });
  }
  const buf=moonBuffer(r), bc=buf.ctx, mid=buf.size/2;
  bc.clearRect(0,0,buf.size,buf.size);
  drawMoonDisc(bc,mid,mid,r,S.illum.phase,S.illum.angle,litColor,"#e7d5a0");
  cx.drawImage(buf.canvas,x-mid,y-mid);
  cx.restore();
 }

 // flat sprites, picked from a day/sunset/night/rain palette set by time-of-day and weather (a discrete snap
 // between palettes, not a per-frame blend -- simpler, and consistent with a flat illustration style). No
 // `ctx.filter` and no per-cloud tint overlay here (that combination used to leave a faint visible rectangle --
 // the sprite's own bounding box -- behind Karu; see the note above buildCloudSpriteSets).
 function drawClouds(w,h,cover){
  if(cover<=0.01)return;
  const t=performance.now()/1000;
  const windSpeed=S.wind.windSpeed||0, windDir=((S.wind.windDir||90)*Math.PI/180);
  const dirSign=Math.cos(windDir)>=0?1:-1;
  const sprites=cloudSpriteSets[cloudPaletteName()];
  for(let li=0;li<CLOUD_LAYERS.length;li++){
   const layer=CLOUD_LAYERS[li];
   for(const c of clouds[li]){
    if(cover<c.minCover)continue;
    const fillIn=clamp((cover-c.minCover)/0.18,0,1);           // fades a cloud in over a short cover range, not a hard pop
    const alpha=layer.alpha*fillIn*clamp(0.35+cover*0.9,0,1);
    if(alpha<=0.02)continue;
    const drift=animated()?(t*(layer.speedPx+windSpeed*1.1)*dirSign/w):0;
    const px=(((c.x+drift)%1.25+1.25)%1.25)*w-w*0.12;
    const py=c.y*h*HORIZON_FRAC+Math.sin(t*0.12+c.bob)*3;
    const sprite=sprites[c.shapeIdx];
    const sw=sprite.w*c.scale*(0.85+cover*0.3), sh=sprite.h*c.scale*(0.85+cover*0.3);
    cx.save();cx.globalAlpha=alpha;
    cx.drawImage(sprite.canvas,px-sw/2,py-sh/2,sw,sh);
    cx.restore();
   }
  }
  if(cover>=0.8){
   cx.fillStyle=`rgba(32,37,47,${clamp((cover-0.55)*0.75,0,0.6)})`;
   cx.fillRect(0,0,w,stage.y+stage.h*HORIZON_FRAC);
  }
 }

 function drawPrecip(w,h){
  if(disp.rain>0.02){
   const n=Math.round(50+disp.rain*260);
   while(drops.length<n)drops.push({x:rnd()*w,y:rnd()*h,v:280+rnd()*180});
   drops.length=n;
   cx.strokeStyle=`rgba(200,220,255,${0.22+0.28*disp.rain})`;cx.lineWidth=1.2;cx.beginPath();
   const dt=animated()?1/30:0;
   for(const d of drops){
    if(animated()){d.y+=d.v*dt;d.x-=20*dt;if(d.y>h){d.y=-10;d.x=rnd()*w*1.1}}
    cx.moveTo(d.x,d.y);cx.lineTo(d.x-3,d.y+13);
   }
   cx.stroke();
  }
  if(disp.snow>0.02){
   const n=Math.round(40+disp.snow*200);
   while(flakes.length<n)flakes.push({x:rnd()*w,y:rnd()*h,v:18+rnd()*26,ph:rnd()*6.28,r:1.2+rnd()*2});
   flakes.length=n;
   cx.fillStyle=`rgba(255,255,255,${0.6+0.3*disp.snow})`;
   const t=performance.now()/1000,dt=animated()?1/30:0;
   for(const f of flakes){
    if(animated()){f.y+=f.v*dt;f.x+=Math.sin(t*0.8+f.ph)*0.5;if(f.y>h){f.y=-4;f.x=rnd()*w}}
    cx.beginPath();cx.arc(f.x,f.y,f.r,0,2*Math.PI);cx.fill();
   }
  }
  if(disp.fog>0.02){
   const g=cx.createLinearGradient(0,h*0.35,0,h);
   g.addColorStop(0,"rgba(205,210,220,0)");g.addColorStop(1,`rgba(205,210,220,${0.14+0.42*disp.fog})`);
   cx.fillStyle=g;cx.fillRect(0,0,w,h);
  }
  if(disp.thunder>0.1){
   const now=performance.now();
   if(now>nextLightningAt&&lightningUntil<now){
    if(rnd()<0.35){
     lightningUntil=now+150+rnd()*150;
     let x=w*(0.15+rnd()*0.6),y=0;
     boltPts=[[x,y]];
     const segs=5+((rnd()*3)|0);
     for(let i=0;i<segs;i++){x+=(rnd()-0.5)*w*0.07;y+=h*0.55/segs;boltPts.push([x,y])}
    }
    nextLightningAt=now+4000+rnd()*14000;
   }
   if(now<lightningUntil&&boltPts){
    cx.fillStyle="rgba(255,255,255,0.1)";cx.fillRect(0,0,w,h);
    cx.save();cx.lineJoin="round";cx.lineCap="round";
    cx.strokeStyle="#e7c24a";cx.lineWidth=7;cx.beginPath();
    boltPts.forEach(([px,py],i)=>i===0?cx.moveTo(px,py):cx.lineTo(px,py));cx.stroke();
    cx.strokeStyle="#fff8d6";cx.lineWidth=3;cx.beginPath();
    boltPts.forEach(([px,py],i)=>i===0?cx.moveTo(px,py):cx.lineTo(px,py));cx.stroke();
    cx.restore();
   }
  }
 }

 function drawTopScrim(w,h){
  const g=cx.createLinearGradient(0,0,0,h*0.26);
  g.addColorStop(0,"rgba(2,4,9,0.55)");g.addColorStop(1,"rgba(2,4,9,0)");
  cx.fillStyle=g;cx.fillRect(0,0,w,h*0.26);
 }

 function drawDebug(w,h){
  if(!debugOn||!S)return;
  const altDeg=(S.sun.altitude*180/Math.PI).toFixed(1), malt=(S.moon.altitude*180/Math.PI).toFixed(1);
  const lines=[`cloud ${Math.round(disp.cloud*100)}%  rain ${disp.rain.toFixed(2)} snow ${disp.snow.toFixed(2)} fog ${disp.fog.toFixed(2)} thunder ${disp.thunder.toFixed(2)}`,
   `sun alt ${altDeg}°  az ${(S.sun.azimuth*180/Math.PI).toFixed(1)}°`,
   `moon alt ${malt}°  phase ${S.illum.phase.toFixed(3)}  illum ${(S.illum.fraction*100).toFixed(1)}%  dist ${Math.round(S.moon.distance)} km`,
   `band x${Math.round(stage.x)} y${Math.round(stage.y)} w${Math.round(stage.w)} h${Math.round(stage.h)}  keepouts ${stage.zones.length}`,
   `bgMode ${bgMode()}  fxMode ${fxMode()}  animated ${animated()}${demoCycle?"  DEMO CYCLE":""}`];
  cx.font="13px monospace";cx.textBaseline="top";
  const pad=8,lh=16,boxW=480,boxH=lines.length*lh+pad*2;
  cx.fillStyle="rgba(0,0,0,0.55)";cx.fillRect(8,8,boxW,boxH);
  cx.fillStyle="#9effc0";
  lines.forEach((l,i)=>cx.fillText(l,8+pad,8+pad+i*lh));
  // the placement band (cyan, dashed) and every keep-out rectangle it was built to avoid (red, dashed)
  cx.save();
  cx.setLineDash([6,4]);cx.lineWidth=2;
  cx.strokeStyle="#5fd0ff";cx.strokeRect(stage.x,stage.y,stage.w,stage.h);
  cx.strokeStyle="#ff6b6b";
  for(const z of stage.zones)cx.strokeRect(z.left,z.top,z.right-z.left,z.bottom-z.top);
  cx.restore();
 }

 // ---- full-moon countdown: a small flat badge, always in the free band so it never overlaps Karu or chat,
 // shown even when the moon is below the horizon. Updated whenever state ticks (about once a second normally).
 let nextFullMoonAt=null;
 function fullMoonText(now,target){
  if(forcedFullMoon)return "Full moon now";
  if(!target)return "";
  const ms=target.getTime()-now.getTime();
  if(Math.abs(ms)<12*3600*1000)return ms>=0?"Full moon tonight":"Full moon now";
  if(ms<0)return "";
  const totalH=Math.floor(ms/3600000), d=Math.floor(totalH/24), h=totalH%24;
  return d>0?`Full moon in ${d}d ${h}h`:`Full moon in ${h}h`;
 }
 function drawFullMoonBadge(){
  if(bgMode()==="off"||!S)return;
  const now=S.t;
  if(!nextFullMoonAt||now.getTime()>nextFullMoonAt.getTime()+3600000)nextFullMoonAt=Astro.nextFullMoon(now);
  const text=fullMoonText(now,nextFullMoonAt);
  if(!text)return;
  cx.save();
  cx.font="13px system-ui, sans-serif";cx.textBaseline="middle";
  const tw=cx.measureText(text).width, padX=10, boxW=tw+padX*2+22, boxH=26;
  const x=stage.x+6, y=stage.y+6;
  cx.fillStyle="rgba(10,14,24,0.45)";
  cx.beginPath();
  if(cx.roundRect)cx.roundRect(x,y,boxW,boxH,13);else cx.rect(x,y,boxW,boxH);
  cx.fill();
  cx.fillStyle="#fdf0c0";cx.beginPath();cx.arc(x+16,y+boxH/2,7,0,2*Math.PI);cx.fill();
  cx.strokeStyle="rgba(140,230,160,0.7)";cx.lineWidth=1.5;cx.beginPath();cx.arc(x+16,y+boxH/2,9.5,0,2*Math.PI);cx.stroke();
  cx.fillStyle="#eaf0ff";cx.fillText(text,x+30,y+boxH/2+1);
  cx.restore();
 }

 function renderStatic(){
  const w=cv.width,h=cv.height;
  if(bgMode()==="off")return;
  if(bgMode()==="static"||!S){cx.fillStyle="#132038";cx.fillRect(0,0,w,h);drawTopScrim(w,h);return}
  const {starV}=drawSky(w,h);
  drawFullMoonBadge();
  if(fxMode()==="off"){drawTopScrim(w,h);drawDebug(w,h);return}
  drawStars(w,h,starV);
  drawMoon();
  drawSun();
  drawClouds(w,h,disp.cloud);
  drawPrecip(w,h);
  drawTopScrim(w,h);
  drawDebug(w,h);
 }

 // ---- the loop: ~24-30 fps when animated, otherwise one draw per state tick (about once a second) ----
 let raf=0,lastDraw=0,lastTick=0;
 function frame(ts){
  raf=0;
  if(!animated()&&!demoCycle)return;   // paused: no further frames until something resumes it (see watchers below)
  raf=requestAnimationFrame(frame);
  if(ts-lastTick>(demoCycle?16:1000)){lastTick=ts;updateState()}
  if(ts-lastDraw<1000/26)return;
  lastDraw=ts;
  renderStatic();
 }
 function kick(){if(!raf&&(animated()||demoCycle)){lastDraw=0;raf=requestAnimationFrame(frame)}}
 function paintOnce(){updateState();renderStatic()}

 addEventListener("resize",()=>{resize();paintOnce()});
 document.addEventListener("visibilitychange",()=>{if(!document.hidden){paintOnce();kick()}});
 let wasSleep=null;
 setInterval(()=>{const s=!!(window.DASH&&window.DASH.mode==="sleep");if(s!==wasSleep){wasSleep=s;paintOnce();kick()}},1000);
 setInterval(()=>{if(!animated()&&!demoCycle)paintOnce()},1000);   // keep static/light modes current without a rAF loop
 setInterval(loadWx,10*60*1000);

 loadWx().then(paintOnce);
 updateState();renderStatic();kick();

 return {
  get state(){return S&&{...S,disp:{...disp},stage:{...stage}}},
  update(){paintOnce();kick()},
  _test:{skyColours,drawMoonDisc,wxFromCode,stagePos,buildSpriteFromPuffs}
 };
})();
if(Sky)window.Sky=Sky;
})();
