"""Tests for sky.js's astronomy (window.SkyAstro -- a from-scratch SunCalc-style implementation), the
weather-code mapping, the sky-colour/star-density logic, and the moon phase geometry, run through
JavaScriptCore (no DOM, no browser needed -- see automations/tests/jsc.py). sky.js tolerates running without a
DOM (it needs document.getElementById only inside the Sky renderer, which it guards against; the astronomy and
pure helper functions are set on window before that point and survive).

    cd ~/karu/taskd && ~/karu/venv/bin/python test_sky.py
"""
import json, math, sys
from datetime import datetime, timedelta, timezone
from automations.tests.jsc import JS

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

def new_ctx():
    ctx = JS()
    ctx.eval('var window={};var location={search:""};')
    try:
        ctx.eval(open("sky.js", encoding="utf-8").read())
    except RuntimeError as e:
        if "document" not in str(e):
            raise   # a real syntax error, not the expected DOM-less partial failure
    return ctx

def j(ctx, expr):
    return json.loads(ctx.eval("JSON.stringify(" + expr + ")"))

BAKU_LAT, BAKU_LON = 40.4093, 49.8671

def iso(dt):
    return dt.isoformat().replace("+00:00", "Z")

ctx = new_ctx()

# ---------------- sunrise/sunset self-consistency: altitude at the computed time is ~the standard -0.833deg ----------------
scenario("sunTimes() self-consistency: the sun's own altitude at sunrise/sunset is ~-0.833 degrees")
for date in ["2026-01-15T12:00:00Z", "2026-06-21T12:00:00Z", "2026-10-17T12:00:00Z", "2026-12-21T12:00:00Z"]:
    times = j(ctx, f'(()=>{{const t=window.SkyAstro.sunTimes(new Date("{date}"),{BAKU_LAT},{BAKU_LON});'
                    'return {sunrise:t.sunrise.toISOString(),sunset:t.sunset.toISOString()}})()')
    for key in ("sunrise", "sunset"):
        pos = j(ctx, f'window.SkyAstro.sunPosition(new Date("{times[key]}"),{BAKU_LAT},{BAKU_LON})')
        alt_deg = pos["altitude"] * 180 / math.pi
        check(f"{date[:10]} {key}: altitude {alt_deg:.3f} deg (~-0.833)", abs(alt_deg - (-0.833)) < 0.25, alt_deg)

# ---------------- cross-check against a real reference (the astral library, for this exact date and place) ----------------
scenario("cross-checked against the astral library's sunrise/sunset for Baku, 2026-10-17")
REFERENCE = {"2026-10-17": ("2026-10-17T06:53", "2026-10-17T17:58")}   # Asia/Baku local time, UTC+4
for date, (ref_rise, ref_set) in REFERENCE.items():
    times = j(ctx, f'(()=>{{const t=window.SkyAstro.sunTimes(new Date("{date}T12:00:00Z"),{BAKU_LAT},{BAKU_LON});'
                    'return {sunrise:t.sunrise.toISOString(),sunset:t.sunset.toISOString()}})()')
    got_rise = datetime.fromisoformat(times["sunrise"].replace("Z", "+00:00")) + timedelta(hours=4)
    got_set = datetime.fromisoformat(times["sunset"].replace("Z", "+00:00")) + timedelta(hours=4)
    ref_rise_dt = datetime.fromisoformat(ref_rise)
    ref_set_dt = datetime.fromisoformat(ref_set)
    d_rise = abs((got_rise.replace(tzinfo=None) - ref_rise_dt).total_seconds()) / 60
    d_set = abs((got_set.replace(tzinfo=None) - ref_set_dt).total_seconds()) / 60
    check(f"{date} sunrise within 5 min of astral's {ref_rise[11:]} (got {got_rise:%H:%M})", d_rise < 5, f"{d_rise:.1f} min off")
    check(f"{date} sunset within 5 min of astral's {ref_set[11:]} (got {got_set:%H:%M})", d_set < 5, f"{d_set:.1f} min off")

# ---------------- seasonal variation: June days are longer than December days, in the northern hemisphere ----------------
scenario("day length: June (summer) is longer than December (winter) in Baku")
def day_length_hours(date):
    t = j(ctx, f'(()=>{{const t=window.SkyAstro.sunTimes(new Date("{date}"),{BAKU_LAT},{BAKU_LON});'
                'return {r:t.sunrise.toISOString(),s:t.sunset.toISOString()}})()')
    r = datetime.fromisoformat(t["r"].replace("Z", "+00:00")); s = datetime.fromisoformat(t["s"].replace("Z", "+00:00"))
    return (s - r).total_seconds() / 3600
june, december = day_length_hours("2026-06-21T12:00:00Z"), day_length_hours("2026-12-21T12:00:00Z")
check(f"June day ({june:.1f}h) is longer than December day ({december:.1f}h)", june > december + 4, (june, december))
check("June day is a long summer day (over 14h, as expected at 40.4N)", june > 14, june)
check("December day is a short winter day (under 10h, as expected at 40.4N)", december < 10, december)

# ---------------- moon: a full lunar cycle reaches both near-new and near-full illumination ----------------
scenario("moonIllumination(): scanning ~35 days reaches both a near-new and a near-full moon")
fractions = []
base = datetime(2026, 1, 1, tzinfo=timezone.utc)
for day in range(0, 35):
    d = base + timedelta(days=day)
    m = j(ctx, f'window.SkyAstro.moonIllumination(new Date("{iso(d)}"))')
    fractions.append(m["fraction"])
check("reaches a near-full moon (fraction > 0.97) within 35 days", max(fractions) > 0.97, max(fractions))
check("reaches a near-new moon (fraction < 0.03) within 35 days", min(fractions) < 0.03, min(fractions))

scenario("moonIllumination(): the synodic month (full moon to full moon) is close to the real ~29.53 days")
# find two consecutive fraction peaks (full moons) by a coarse scan + refinement
days_scan = [(base + timedelta(days=d)) for d in range(0, 90)]
fracs = [j(ctx, f'window.SkyAstro.moonIllumination(new Date("{iso(d)}")).fraction') for d in days_scan]
peaks = [i for i in range(1, len(fracs) - 1) if fracs[i] > fracs[i-1] and fracs[i] > fracs[i+1] and fracs[i] > 0.9]
check("found at least two full moons within 90 days", len(peaks) >= 2, peaks)
if len(peaks) >= 2:
    gap_days = peaks[1] - peaks[0]
    check(f"the gap between them ({gap_days} days) is close to the synodic month (~29.53 days)", 27 <= gap_days <= 32, gap_days)

# ---------------- moon phase geometry (the terminator-ellipse construction used for drawing) ----------------
scenario("SkyMoonGeometry(): known phase -> shape")
cases = [
    (0.0, {"rightLit": True, "crescent": True}, 1.0),      # new: fully dark (ellipse = full circle, in dark colour)
    (0.25, {"rightLit": True, "crescent": False}, 0.0),    # first quarter: half moon, right lit
    (0.5, {"rightLit": False, "crescent": False}, 1.0),    # full: fully lit (ellipse = full circle, in lit colour)
    (0.75, {"rightLit": False, "crescent": False}, 0.0),   # last quarter: half moon, left lit (k=0: crescent flag is moot here)
]
for phase, expect, expect_k in cases:
    g = j(ctx, f"window.SkyMoonGeometry({phase})")
    check(f"phase {phase}: rightLit={g['rightLit']}, crescent={g['crescent']} (expected {expect})",
          g["rightLit"] == expect["rightLit"] and g["crescent"] == expect["crescent"], g)
    check(f"phase {phase}: terminator ellipse k={g['k']:.3f} (expected ~{expect_k})", abs(g["k"] - expect_k) < 1e-6, g["k"])
# a thin waxing crescent (just past new) should have k close to 1 (mostly dark)
g = j(ctx, "window.SkyMoonGeometry(0.05)")
check("a thin waxing crescent (phase 0.05) is mostly the dark ellipse (k > 0.8)", g["k"] > 0.8, g)
# a waxing gibbous (just past quarter, heading to full) should have k growing from 0
g = j(ctx, "window.SkyMoonGeometry(0.4)")
check("a waxing gibbous (phase 0.4) has a mid-sized lit ellipse (0.2 < k < 0.9)", 0.2 < g["k"] < 0.9 and not g["crescent"], g)

# ---------------- weather code -> effect intensities ----------------
scenario("SkyWx(): known WMO weather codes")
WX_CASES = [
    (None, {"rain": 0, "snow": 0, "fog": 0, "thunder": 0}, "no data: calm"),
    (0, {"rain": 0, "snow": 0, "fog": 0, "thunder": 0}, "clear sky"),
    (45, {"fog": 0.6}, "fog"),
    (51, {"rain": 0.3}, "light drizzle"),
    (61, {"rain": 0.6}, "slight rain"),   # codes 58-64: moderate rain intensity; 51-57 (drizzle) is the lighter 0.3 bucket
    (65, {"rain": 1}, "heavy rain"),
    (71, {"snow": 0.6}, "slight snow fall"),
    (95, {"thunder": 1}, "thunderstorm"),
]
for code, expect, label in WX_CASES:
    got = j(ctx, f"window.SkyWx({json.dumps(code)})")
    ok = all(abs(got.get(k, 0) - v) < 1e-9 for k, v in expect.items())
    check(f"code {code} ({label}): {expect}", ok, got)

# ---------------- sky colours / star density by sun altitude and cloud cover ----------------
scenario("SkyColours(): stars are fully visible at night, invisible in daylight")
night = j(ctx, "window.SkyColours(-30)")
day = j(ctx, "window.SkyColours(45)")
check("deep night: starV is 1 (fully visible, before cloud is even considered)", night["starV"] == 1, night)
check("full daylight: starV is 0", day["starV"] == 0, day)
check("night sky is darker (lower) than day sky (top colour channel sum)",
      sum(int(night["top"][i:i+2], 16) for i in (1, 3, 5)) < sum(int(day["top"][i:i+2], 16) for i in (1, 3, 5)),
      (night["top"], day["top"]))

scenario("SkyStarDensity(): cloud cover dims the star field proportionally")
check("no cloud: full star density", j(ctx, "window.SkyStarDensity(1, 0)") == 1)
check("50% cloud: half the star density", abs(j(ctx, "window.SkyStarDensity(1, 0.5)") - 0.5) < 1e-9)
check("100% cloud: no stars at all, even on a moonless night", j(ctx, "window.SkyStarDensity(1, 1)") == 0)
check("no stars in daylight regardless of cloud (starV already 0)", j(ctx, "window.SkyStarDensity(0, 0)") == 0)


# ---------------- full moon countdown: Astro.nextFullMoon(), a Meeus periodic-terms formula (ch.49) ----------------
scenario("nextFullMoon(): cross-checked against two well-documented total lunar eclipses (which only ever happen "
         "at a full moon, and whose timings are precisely recorded) -- the strongest ground truth available here")
ECLIPSES = [
    ("2019-01-20T12:00:00Z", "2019-01-21T05:12:00Z", "Super Blood Wolf Moon"),
    ("2021-05-25T12:00:00Z", "2021-05-26T11:19:00Z", "Super Flower Blood Moon"),
]
for start, ref, label in ECLIPSES:
    got_s = j(ctx, f'window.SkyAstro.nextFullMoon(new Date("{start}")).toISOString()')
    got = datetime.fromisoformat(got_s.replace("Z", "+00:00"))
    ref_dt = datetime.fromisoformat(ref.replace("Z", "+00:00"))
    diff_min = abs((got - ref_dt).total_seconds()) / 60
    check(f"{label} eclipse ({ref}): nextFullMoon within 15 min (got {got.isoformat()})", diff_min < 15, f"{diff_min:.1f} min off")

scenario("nextFullMoon(): always in the future, and consecutive full moons are a synodic month apart")
d = datetime(2026, 3, 1, tzinfo=timezone.utc)
prev = None
for _ in range(6):
    got_s = j(ctx, f'window.SkyAstro.nextFullMoon(new Date("{iso(d)}")).toISOString()')
    got = datetime.fromisoformat(got_s.replace("Z", "+00:00"))
    check(f"nextFullMoon({d:%Y-%m-%d}) = {got.isoformat()} is after the given date", got > d, (d, got))
    if prev:
        gap = (got - prev).total_seconds() / 86400
        check(f"gap since the previous one ({gap:.1f} days) is close to the synodic month (~29.53 days)", 27 <= gap <= 32, gap)
    prev = got
    d = got + timedelta(days=1)   # jump just past it, to find the NEXT one on the next iteration

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
