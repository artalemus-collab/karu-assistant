"""Home Assistant presence/location and Open-Meteo weather, shared by api.py's /dash/people and /dash/weather
routes AND the chat/voice "what's the weather" / "where is X" answers (intent.py) -- a plain function call, not
a self-HTTP round trip, since intent.py runs in the same process as these routes.
"""
import os, time, unicodedata
import config
import httpx

HA = config.service("home_assistant")
HA_TOKEN_FILE = config.data("ha_token")


def _ha(path):
    t = open(HA_TOKEN_FILE).read().strip()
    r = httpx.get(HA + path, headers={"Authorization": "Bearer " + t}, timeout=8)
    return r.json() if r.status_code == 200 else None


def person_name(s):
    """A person.* state -> the name Karu uses: Home Assistant's friendly name without emoji or other symbols
    ("The partner🐁" -> "Robin"; the partner added the mouse on 2026-11-09 and every arrival of hers was then "not in PEOPLE")."""
    raw = (s.get("attributes") or {}).get("friendly_name") or s["entity_id"].split(".", 1)[-1]
    clean = "".join(c for c in raw if unicodedata.category(c)[0] in "LNMPZ" and c not in "\u200d\ufe0f")
    return " ".join(clean.split()) or raw


def home_coords():
    try:
        if os.path.exists(HA_TOKEN_FILE):
            z = _ha("/api/states/zone.home")
            if z: return z["attributes"]["latitude"], z["attributes"]["longitude"]
    except Exception:
        pass
    return config.LAT, config.LON


def people():
    """{"home": {lat, lon}, "people": [{"name", "home": bool, "lat", "lon"}, ...]} -- the shape /dash/people has
    always returned (unchanged, so the map widget and sky.js's location fetch keep working)."""
    if not os.path.exists(HA_TOKEN_FILE):
        return {"error": "no_ha_token"}
    try:
        states = _ha("/api/states")
    except Exception:
        return {"error": "ha_unreachable"}
    if states is None:
        return {"error": "ha_token_rejected"}
    pick = lambda dom: [s for s in states if s["entity_id"].startswith(dom + ".")]
    ppl = pick("person") or [s for s in pick("device_tracker") if s["attributes"].get("latitude") is not None]
    lat, lon = home_coords()
    return {"home": {"lat": lat, "lon": lon}, "people": [
        {"name": person_name(s) if s["entity_id"].startswith("person.") else s["attributes"].get("friendly_name", s["entity_id"]), "home": s["state"] == "home",
         "lat": s["attributes"].get("latitude"), "lon": s["attributes"].get("longitude"),
         "acc": s["attributes"].get("gps_accuracy"), "state": s["state"]} for s in ppl]}


def people_locations():
    """{"Alex": "home", "Robin": "Robin's work", ...} -- unlike people() above, this keeps the real HA state (a
    zone's slug, "home", or "not_home") and resolves it to the zone's own friendly name, for a spoken answer
    ("where is the partner") where "home"/bool isn't enough. Returns {} if Home Assistant isn't reachable."""
    if not os.path.exists(HA_TOKEN_FILE):
        return {}
    try:
        states = _ha("/api/states")
    except Exception:
        return {}
    if states is None:
        return {}
    zone_name = {s["entity_id"].split(".", 1)[1]: s["attributes"].get("friendly_name", s["entity_id"])
                 for s in states if s["entity_id"].startswith("zone.")}
    out = {}
    for s in states:
        if not s["entity_id"].startswith("person."):
            continue
        name = person_name(s)
        state = s["state"]
        if state == "home":
            out[name] = "home"
        elif state == "not_home":
            out[name] = "away"
        else:
            out[name] = zone_name.get(state, state.replace("_", " "))
    return out


WX_TTL = 600   # 10 min -- the dashboard sky (clouds, rain/snow/fog) wants fresher data than a daily-forecast panel would
_wx = {"t": 0, "d": None}


def weather():
    """Open-Meteo, cached WX_TTL (no API key; server-side only -- the browser never calls an external API).
    "current" carries temperature_2m/weather_code (used by the weather panel, the chat "what's the weather"
    answer, and ctx.weather_summary()) plus cloud_cover/precipitation/wind_speed_10m/wind_direction_10m (used
    by the dashboard's backgrounds, see sky.js and scene.js; scene.js also uses is_day and daily sunrise/sunset). On a fetch failure, the last good reading is kept and
    reused for up to 3 hours (never breaks the dashboard); only once that's also gone does this raise."""
    if _wx["d"] and time.time() - _wx["t"] < WX_TTL:
        return _wx["d"]
    lat, lon = home_coords()
    try:
        r = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={"latitude": lat, "longitude": lon,
            "current": "temperature_2m,weather_code,cloud_cover,precipitation,wind_speed_10m,wind_direction_10m,is_day", "timezone": "auto", "forecast_days": 5,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset"}).json()
        _wx.update(t=time.time(), d={"current": r["current"], "daily": r["daily"]})
    except Exception:
        if not _wx["d"]:
            raise
        if time.time() - _wx["t"] > 3 * 3600:
            _wx["t"] = time.time() - WX_TTL + 60   # stale beyond 3h: retry again in ~1 min, not next poll
    return _wx["d"]


STATION = "sensor.weather_station_"   # The owner's own weather station (ESPHome, in Home Assistant)
ST_TEMP = STATION + "outdoor_temperature_bmp280"
ST_KEYS = {"outdoor_temperature_bmp280": "temp", "outdoor_temperature_dht11": "temp2", "outdoor_humidity": "humidity",
           "outdoor_pressure": "pressure", "rain_level": "rain", "light_level": "light"}
_st = {"t": 0, "d": None}


def _num(v):
    try: return round(float(v), 1)
    except (TypeError, ValueError): return None


def station():
    """The house's weather station for the dashboard's button by the little house: the readings now, and the last
    24 h of temperature (one point per 15 min, for the sparkline and today's low/high) and pressure (for its 3 h
    trend). {"ok": false} when Home Assistant or the station is off. Cached 60 s (the station reports every ~minute)."""
    if _st["d"] and time.time() - _st["t"] < 60:
        return _st["d"]
    from datetime import datetime, timedelta, timezone
    from urllib.parse import quote
    try:
        states = {s["entity_id"]: s for s in (_ha("/api/states") or []) if s["entity_id"].startswith(STATION)}
    except Exception:
        return {"ok": False}
    now = {k: _num(states.get(STATION + e, {}).get("state")) for e, k in ST_KEYS.items()}
    seen = max((s.get("last_reported") or s.get("last_updated") or "" for s in states.values()
                if s["state"] not in ("unknown", "unavailable")), default="")
    if now["temp"] is None and now["temp2"] is not None:
        now["temp"] = now["temp2"]
    out = {"ok": now["temp"] is not None, **now, "seen": seen, "temps": [], "lo": None, "hi": None, "trend": None}
    try:
        since = quote((datetime.now(timezone.utc) - timedelta(hours=24)).isoformat())
        hist = _ha(f"/api/history/period/{since}?filter_entity_id={ST_TEMP},{STATION}outdoor_pressure"
                   "&minimal_response&no_attributes") or []
        series = {}
        for rows in hist:
            eid = rows[0]["entity_id"] if rows else ""
            series[eid] = [(datetime.fromisoformat(r["last_changed"]).timestamp(), _num(r["state"])) for r in rows]
        temps = [(t, v) for t, v in series.get(ST_TEMP, []) if v is not None]
        if temps:
            buckets = {}
            for t, v in temps: buckets.setdefault(int(t // 900), []).append(v)
            out["temps"] = [[k * 900, round(sum(v) / len(v), 1)] for k, v in sorted(buckets.items())]
            vs = [v for _, v in temps]; out["lo"], out["hi"] = min(vs), max(vs)
        pres = [(t, v) for t, v in series.get(STATION + "outdoor_pressure", []) if v is not None]
        if pres and now["pressure"] is not None and pres[-1][0] - pres[0][0] > 2.5 * 3600:
            ago = [v for t, v in pres if t <= time.time() - 3 * 3600] or [pres[0][1]]
            d = now["pressure"] - ago[-1]
            out["trend"] = "rising" if d > 1 else "falling" if d < -1 else "steady"
    except Exception:
        pass
    _st.update(t=time.time(), d=out)
    return out
