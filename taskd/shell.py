"""The dashboard as a shell: apps open in windows (tabs) on /dash. See shell.js for the page side.

    No token:       GET /shell.js, GET /app (the old assistant page, one app at a time: /app?only=chat)
    Any user:       GET /dash/frame-check?url=...  -> {"ok": bool, "why": str}

frame-check answers one question for "Open a website…": will this site agree to be shown inside the dashboard? Many
refuse (X-Frame-Options, or a CSP frame-ancestors that doesn't include us); those open in a browser tab instead.
It only reads the response headers (never the page) and tells the page yes/no, so it can't be used to read anything.
"""
import os, re, urllib.parse
import config
import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

HERE = os.path.dirname(os.path.abspath(__file__))
DASH_HOST = urllib.parse.urlsplit(config.URL).hostname   # the dashboard's own address (tailscale serve :10000)

public = APIRouter()
router = APIRouter()   # api.py adds users.member

@public.get("/shell.js", include_in_schema=False)
def shell_js(): return FileResponse(os.path.join(HERE, "shell.js"), media_type="application/javascript", headers={"Cache-Control": "no-cache"})

@public.get("/app", response_class=HTMLResponse, include_in_schema=False)
def app_page():
    return HTMLResponse(open(os.path.join(HERE, "ui.html"), encoding="utf-8").read(), headers={"Cache-Control": "no-cache"})


def frameable(headers, url):
    """(ok, why) from a response's headers: may a page on DASH_HOST show `url` in an iframe?"""
    for csp in headers.get_list("content-security-policy") if hasattr(headers, "get_list") else [headers.get("content-security-policy", "")]:
        m = re.search(r"(?:^|;)\s*frame-ancestors\s+([^;]*)", csp or "", re.I)
        if not m: continue
        srcs = m.group(1).split()
        if "*" in srcs or any(DASH_HOST in s.lower() for s in srcs): return True, ""
        return False, "the site only allows itself to be shown in its own pages"
    xfo = (headers.get("x-frame-options") or "").strip().lower()
    if xfo in ("deny", "sameorigin") or xfo.startswith("allow-from"):
        return False, "the site refuses to be shown inside another page"
    return True, ""


@router.get("/dash/frame-check", include_in_schema=False)
def frame_check(url: str):
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or len(url) > 2000: raise HTTPException(400, "an http(s) address, please")
    try:
        with httpx.Client(timeout=6, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/130 Safari/537.36"}) as c:
            with c.stream("GET", url) as r:   # headers only: the body is never read
                ok, why = frameable(r.headers, str(r.url))
                if ok and r.status_code >= 400: return {"ok": True, "why": f"the site answered {r.status_code}"}
                return {"ok": ok, "why": why}
    except httpx.HTTPError:
        return {"ok": False, "why": "couldn't reach it from the server"}
