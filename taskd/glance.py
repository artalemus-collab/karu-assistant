"""The phone app's main screen in one call: greeting, weather, what's next, who's home, the server, the house music.

    GET /phone/glance   {"greeting", "name", "date", "weather": {"temp", "text", "icon", "high", "low"},
                         "next": {"when", "title"} | null, "people": [{"name", "home"}],
                         "server": {"ok", "text"}, "house_music": {"title", "artist", "playing"} | null,
                         "village": {"people": [{"name", "home", "state", "km"}]},   (for /phone/stage's street)
                         "sky": {"tod", "cond", "intensity", "cover", "sun", "night"},   (every screen's background, SkyView.java)
                         "home": {"temp", "humidity"} | null}   (the house's weather station: the home-screen widget, KaruWidget.java)
    GET /phone/karu     the dashboard's Karu (karu.js) alone on a transparent page
    GET /phone/stage    the app's main screen behind everything: the dashboard's real-weather sky (scene.js), Karu on
                        his mound (karu.js, karustage.js) and the family's street (village.js). Nothing private in it:
                        the app passes the people in (stagePeople) and says where Karu's stage is (stagePlace).

Every part is best effort: one that fails (Home Assistant down, no internet for the weather) is left out, the rest
still comes back. Times and days are the home time zone.
"""
import json, time
import config
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends
import users
from fastapi.responses import HTMLResponse

TZ = config.TZ
router = APIRouter()   # api.py includes this one with the token dependency
public = APIRouter()   # /phone/karu: only the bear, nothing private

# WMO weather codes (Open-Meteo) -> words and an icon
WX = [((0,), "clear", "☀"), ((1, 2), "mostly clear", "🌤"), ((3,), "cloudy", "☁"), ((45, 48), "fog", "🌫"),
      ((51, 53, 55, 56, 57), "drizzle", "🌦"), ((61, 63, 65, 66, 67), "rain", "🌧"), ((71, 73, 75, 77), "snow", "❄"),
      ((80, 81, 82), "showers", "🌦"), ((85, 86), "snow showers", "🌨"), ((95, 96, 99), "thunderstorms", "⛈")]


def _wx(code, day=True):
    for codes, text, icon in WX:
        if code in codes:
            if not day and icon in ("☀", "🌤"): icon = "🌙"
            return text, icon
    return "", "🌡"


def _try(fn):
    try: return fn()
    except Exception: return None


def _weather():
    import dashdata
    w = dashdata.weather(); c = w["current"]; d = w.get("daily") or {}
    text, icon = _wx(c.get("weather_code"), bool(c.get("is_day", 1)))
    return {"temp": round(c["temperature_2m"]), "text": text, "icon": icon,
            "high": round(d["temperature_2m_max"][0]) if d.get("temperature_2m_max") else None,
            "low": round(d["temperature_2m_min"][0]) if d.get("temperature_2m_min") else None}


def _sky(now):
    """The weather scene's own classification (scene.js classify/timeOfDay), for the app's native background:
    tod night | dawn | day | golden | dusk (from today's real sunrise/sunset), cond clear | partly | cloudy | fog |
    rain | storm | snow; sun / night: how far through the day / the night (0-1), where the sun or moon stands."""
    import dashdata
    w = dashdata.weather(); c = w.get("current") or {}; d = w.get("daily") or {}
    code = c.get("weather_code") or 0
    cc = c.get("cloud_cover"); cc = cc if cc is not None else 90 if code >= 3 else 45 if code >= 1 else 5
    cond = ("storm" if code >= 95 else "snow" if 71 <= code <= 77 or code in (85, 86) else
            "rain" if 51 <= code <= 67 or 80 <= code <= 82 else "fog" if code in (45, 48) else
            "cloudy" if code == 3 or cc > 78 else "partly" if code >= 1 or cc > 25 else "clear")
    inten = {51: .3, 53: .4, 55: .5, 56: .4, 57: .5, 61: .5, 63: .75, 65: 1, 66: .6, 67: 1, 80: .55, 81: .8, 82: 1,
             71: .4, 73: .7, 75: 1, 77: .5, 85: .6, 86: 1, 95: .9, 96: 1, 99: 1}.get(code, .6)
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    try: sr, ss = (datetime.fromisoformat(d[k][0]).replace(tzinfo=TZ) for k in ("sunrise", "sunset"))
    except (KeyError, IndexError, TypeError, ValueError): sr, ss = day0.replace(hour=7), day0.replace(hour=18)
    M = timedelta(minutes=1)
    tod = ("night" if now < sr - 50 * M or now > ss + 45 * M else "dawn" if now < sr + 50 * M else
           "day" if now < ss - 95 * M else "golden" if now < ss - 15 * M else "dusk")
    span = (ss - sr).total_seconds()
    sun = min(1, max(0, (now - sr).total_seconds() / span))
    night = min(1, max(0, ((now - ss).total_seconds() % 86400) / (86400 - span)))
    return {"tod": tod, "cond": cond, "intensity": inten, "cover": cc / 100, "sun": round(sun, 3), "night": round(night, 3)}


def _next(now):
    import agenda, phone
    for e in phone.merged_events(now.date(), 14):
        if e["day"] == now.date().isoformat() and e["time"] and e["time"] < now.strftime("%H:%M"): continue
        d = datetime.fromisoformat(e["day"]).date()
        dn = agenda.day_name(d, now.date())
        return {"when": dn[0].upper() + dn[1:] + (" " + e["time"] if e["time"] else ""), "title": e["title"]}
    return None


def _people():
    import autobridge
    return [{"name": p["name"], "home": bool(p["home"])} for p in autobridge.people().get("people", [])]


NAMES = config.HA_NAMES   # Home Assistant's names -> what Karu says (as dash.html's NAMES)


def _village():
    import autobridge
    return {"people": [{"name": NAMES.get(p["name"], p["name"]), "home": bool(p["home"]), "state": p["state"], "km": p["km"]}
                       for p in autobridge.people().get("people", [])]}


def _server():
    import monitor
    s = monitor._last["snapshot"]
    if not s or time.time() - s["ts"] > 120: s = monitor.snapshot()
    if s["problems"]: return {"ok": False, "text": s["problems"][0]["title"] + (f" +{len(s['problems']) - 1}" if len(s["problems"]) > 1 else "")}
    up = sum(c["state"] == "running" for c in s["containers"])
    return {"ok": True, "text": f"All good · {up}/{len(s['containers'])}"}


def _house_music():
    import music
    s = music.state(); t = s.get("track")
    if not t: return None
    return {"title": t.get("title"), "artist": t.get("artist"), "playing": bool(s.get("playing"))}


def _home():
    """The house's weather station now, or None when it's off or silent for 30 min (intent.station_sentence's rule)."""
    import dashdata
    from datetime import timezone
    st = dashdata.station()
    if not st.get("ok") or st.get("temp") is None: return None
    try:
        if (datetime.now(timezone.utc) - datetime.fromisoformat(st["seen"])).total_seconds() > 1800: return None
    except (KeyError, ValueError, TypeError): pass
    return {"temp": round(st["temp"], 1), "humidity": round(st["humidity"]) if st.get("humidity") is not None else None}


@router.get("/phone/glance")
def glance(me: dict = Depends(users.member)):
    import phone
    users.SPEAKER.set(me["id"]); phone.OWNER.set(me["id"])   # (their next event: their phone's calendar with Karu's)
    now = datetime.now(TZ)
    h = now.hour
    greeting = "Good night" if h < 5 else "Good morning" if h < 12 else "Good afternoon" if h < 18 else "Good evening"
    return {"greeting": greeting, "name": me["name"] if me["id"] != "home" else "", "date": now.strftime("%A %-d %B"),
            "weather": _try(_weather), "next": _try(lambda: _next(now)), "people": _try(_people) or [],
            "server": _try(_server), "house_music": _try(_house_music), "village": _try(_village), "sky": _try(lambda: _sky(now)),
            "home": _try(_home)}


KARU_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<style>html,body{margin:0;height:100%;background:transparent;overflow:hidden;-webkit-tap-highlight-color:transparent}
#box{position:absolute;inset:0;display:flex;align-items:flex-end;justify-content:center}
#box svg{height:100%;width:auto;overflow:visible}</style></head>
<body><div id="box"></div><script src="/karu.js"></script><script>
// The app sets his state (wait | listen | speak | dance | sleep | excited), feeds the voice level while he talks,
// and hears about taps through window.KaruApp.
const box=document.getElementById("box");
window.karuState=(s,hype,music)=>Karu.frame(box,s,0,{hype:!!hype,music:!!music});
window.karuVoice=v=>Karu.voice&&Karu.voice(v);
window.karuCue=g=>Karu.cue(g);
karuState("wait");
box.addEventListener("click",()=>{Karu.poke();if(window.KaruApp)KaruApp.tap()});
</script></body></html>"""


STAGE_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<style>html,body{margin:0;height:100%;background:#0a1020;overflow:hidden;-webkit-tap-highlight-color:transparent;font-family:system-ui,sans-serif}
#scene{position:fixed;inset:0;width:100%;height:100%;display:block}
#foxpanel{position:absolute;left:0;right:0;top:30%;height:40%;overflow:visible}
#foxbox{position:absolute;left:0;right:0;top:0;bottom:0;display:flex;align-items:flex-end;justify-content:center;z-index:2;pointer-events:none}
#foxbox svg{height:min(78%,190px);width:auto;max-width:60%;overflow:visible;pointer-events:auto}
/* no taller than ~190 px: the street beside him (village.js) needs room on a phone's width, or it hides itself */
#foxglow{position:absolute;left:50%;bottom:0;width:70%;max-width:300px;aspect-ratio:3;translate:-50% 40%;border-radius:50%;pointer-events:none;z-index:1;
 background:radial-gradient(closest-side,currentColor,transparent);opacity:.35;color:#ffd54a;transition:color .6s,opacity .6s}
body[data-s=listen] #foxglow{color:#ff5a7a;opacity:.6}body[data-s=think] #foxglow{color:#8e6cff;opacity:.6}
body[data-s=speak] #foxglow{color:#ffc94a;opacity:.6}body[data-s=dance] #foxglow{color:#4fe3c1;opacity:.55}
</style></head>
<body class="bg-weather"><canvas id="scene"></canvas>
<div id="foxpanel"><div id="foxglow"></div><div id="foxbox"></div></div>
<script>window.KARU_HOME=__HOME_JSON__</script><script src="/scene.js"></script><script src="/karu.js"></script><script src="/karustage.js"></script><script src="/village.js"></script><script>
// The app (KaruStage.java) drives this page: Karu's state and voice as on /phone/karu, where his stage sits on the
// screen (CSS px, the gap between the app's top and bottom parts), and the people, as dash.html's "dash-people".
const box=document.getElementById("foxbox"),fp=document.getElementById("foxpanel");
window.karuState=(s,hype,music)=>{document.body.dataset.s=s;Karu.frame(box,s,0,{hype:!!hype,music:!!music})};
window.karuVoice=v=>Karu.voice&&Karu.voice(v);
window.karuCue=g=>Karu.cue(g);
window.stagePlace=(top,h)=>{fp.style.top=top+"px";fp.style.height=Math.max(120,h)+"px";dispatchEvent(new Event("resize"));KaruStage&&KaruStage.place()};
window.stagePeople=j=>dispatchEvent(new CustomEvent("dash-people",{detail:j}));
// day/dusk/night from the scene's real sunrise/sunset, as on the dashboard (the mound, lantern and street follow it)
setInterval(function tod(){const sp=window.Scene&&window.Scene.params,h=new Date().getHours();
 const t=sp?{night:"night",dawn:"dusk",dusk:"dusk",day:"day",golden:"day"}[sp.tod]:h>=8&&h<17?"day":(h>=6&&h<8)||(h>=17&&h<20)?"dusk":"night";
 for(const x of["day","dusk","night"])document.body.classList.toggle("tod-"+x,x===t);return tod}(),5000);
karuState("wait");
box.addEventListener("click",()=>{Karu.poke();if(window.KaruApp)KaruApp.tap()});
</script></body></html>"""


@public.get("/phone/stage", response_class=HTMLResponse)
def stage_page():
    return HTMLResponse(STAGE_PAGE.replace("__HOME_JSON__", json.dumps({k: config.page()[k] for k in ("tz", "people", "dog")}).replace("<", "\\u003c")), headers={"Cache-Control": "no-cache"})


@public.get("/phone/karu", response_class=HTMLResponse)
def karu_page():
    return HTMLResponse(KARU_PAGE, headers={"Cache-Control": "no-cache"})
