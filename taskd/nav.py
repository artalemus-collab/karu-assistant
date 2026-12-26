"""Navigator: web/recipe/YouTube search and readable page views for the dashboard.

Like the music player, the server holds the state (GET /nav/state) and the dashboard follows it.
All remote pages are fetched here by safe_fetch(), which only ever connects to public addresses.
"""
import os, re, json, time, html, socket, ipaddress, threading, unicodedata, urllib.parse
import config
from concurrent.futures import ThreadPoolExecutor
import httpx, trafilatura
from fastapi import APIRouter, HTTPException

UA = "FlickNavigator/1.0 (personal home dashboard reader)"   # browser-like UAs got more 403s in testing
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 10
MAX_REDIRECTS = 4
HTML_TYPES = ("text/html", "application/xhtml+xml")

router = APIRouter()

# ---------------- SSRF-safe fetch ----------------
class FetchError(Exception): pass

CGNAT = ipaddress.ip_network("100.64.0.0/10")      # carrier-grade NAT, includes Tailscale
NAT64 = ipaddress.ip_network("64:ff9b::/96")

def bad_ip(ip):
    ip = ipaddress.ip_address(ip)
    if ip.version == 6:
        if ip.ipv4_mapped: return bad_ip(ip.ipv4_mapped)
        if ip.sixtofour: return bad_ip(ip.sixtofour)
        if ip.teredo: return bad_ip(ip.teredo[1])
        if ip in NAT64: return bad_ip(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return (ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast or ip.is_reserved
            or ip.is_unspecified or (ip.version == 4 and ip in CGNAT) or not ip.is_global)

def _check_url(url):
    """-> (scheme, host, port, pinned public ip). Raises FetchError if anything is off."""
    try: u = urllib.parse.urlsplit(url)
    except ValueError: raise FetchError("bad URL")
    if u.scheme not in ("http", "https"): raise FetchError("only http and https links")
    if u.username or u.password: raise FetchError("links with a user name are not allowed")
    host = (u.hostname or "").rstrip(".")
    try: port = u.port or (443 if u.scheme == "https" else 80)
    except ValueError: raise FetchError("bad port")
    if not host: raise FetchError("no host")
    if port not in (80, 443): raise FetchError("only standard web ports")
    try: infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError): raise FetchError("could not resolve " + host)
    ips = list(dict.fromkeys(i[4][0] for i in infos))
    if not ips or any(bad_ip(ip) for ip in ips): raise FetchError("that address is not on the public internet")
    return u.scheme, host, port, ips[0]

def safe_fetch(url, timeout=TIMEOUT):
    """GET an HTML page. Connects only to the checked IP (no DNS rebinding), re-checks every redirect,
    10 s timeout, 2 MB cap, HTML only. -> (final_url, headers, text)"""
    deadline = time.time() + timeout
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=timeout, verify=True) as c:
        for _ in range(MAX_REDIRECTS + 1):
            scheme, host, port, ip = _check_url(url)
            u = urllib.parse.urlsplit(url)
            netloc = (f"[{ip}]" if ":" in ip else ip) + ("" if port == (443 if scheme == "https" else 80) else f":{port}")
            pinned = urllib.parse.urlunsplit((scheme, netloc, u.path or "/", u.query, ""))
            hosthdr = host if port in (80, 443) else f"{host}:{port}"
            req = c.build_request("GET", pinned, headers={"Host": hosthdr, "User-Agent": UA, "Accept": "text/html,application/xhtml+xml",
                                                          "Accept-Language": "en,*;q=0.5"},
                                  extensions={"sni_hostname": host} if scheme == "https" else {})
            try:
                r = c.send(req, stream=True)
            except httpx.TimeoutException:
                raise FetchError(f"{host} took too long") from None
            except httpx.HTTPError:
                raise FetchError(f"could not connect to {host}") from None
            try:
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("location")
                    if not loc: raise FetchError("redirect without a location")
                    url = urllib.parse.urljoin(url, loc); continue
                if r.status_code != 200: raise FetchError(f"{host} answered {r.status_code}")
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if ctype not in HTML_TYPES: raise FetchError("not a web page (" + (ctype or "unknown type") + ")")
                if int(r.headers.get("content-length") or 0) > MAX_BYTES: raise FetchError("page too large")
                buf = bytearray()
                for chunk in r.iter_bytes():           # decoded, so the cap also limits compression bombs
                    buf += chunk
                    if len(buf) > MAX_BYTES: raise FetchError("page too large")
                    if time.time() > deadline: raise FetchError("page took too long")
                return url, dict(r.headers), bytes(buf).decode(r.encoding or "utf-8", errors="replace")
            except httpx.HTTPError:
                raise FetchError(f"{host} stopped responding") from None
            finally:
                r.close()
        raise FetchError("too many redirects")

_cache, _cl = {}, threading.Lock()
def fetch(url, timeout=TIMEOUT):
    """safe_fetch with a 10-minute cache (search enrichment fetches the pages that are opened next)."""
    with _cl:
        hit = _cache.get(url)
        if hit and time.time() - hit[0] < 600: return hit[1]
    res = safe_fetch(url, timeout)
    with _cl:
        _cache[url] = (time.time(), res)
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:-30]: _cache.pop(k)
    return res

# ---------------- page parsing ----------------
def _clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(s or "")))).strip()

def _dur(s):
    """ISO 8601 duration (PT1H20M) -> '1 h 20 min'."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:[\d.]+S)?", str(s or "").strip(), re.I)
    if not m or not any(m.groups()): return _clean(s) or None
    d, h, mi = (int(x or 0) for x in m.groups())
    h += 24 * d
    return " ".join(p for p in (f"{h} h" if h else "", f"{mi} min" if mi else "") if p) or None

def _img(v):
    if isinstance(v, list): v = v[0] if v else None
    if isinstance(v, dict): v = v.get("url") or v.get("contentUrl")
    return v if isinstance(v, str) and v.startswith(("http://", "https://")) else None

def _types(o):
    t = o.get("@type", []) if isinstance(o, dict) else []
    return {x.lower() for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)}

def _find_recipe(o):
    if isinstance(o, list):
        for x in o:
            r = _find_recipe(x)
            if r: return r
    elif isinstance(o, dict):
        if "recipe" in _types(o): return o
        for k in ("@graph", "mainEntity", "mainEntityOfPage", "itemListElement"):
            if k in o:
                r = _find_recipe(o[k])
                if r: return r
    return None

def _steps(ins):
    steps, sections = [], []
    def walk(x, section=None, one=False):
        if isinstance(x, str):   # plain text: one step per line, or split real "1. ... 2. ..." numbering
            parts = [p for p in _clean_keep_lines(x).split("\n") if p.strip()]
            if one: parts = [" ".join(parts)]
            elif len(parts) == 1 and re.match(r"\s*1[.)]\s", parts[0]) and re.search(r"\s2[.)]\s", parts[0]):
                parts = re.split(r"\s(?=\d{1,2}[.)]\s)", parts[0])
            for p in parts:
                t = _clean(p)
                if t: steps.append(re.sub(r"^\d+[.)]\s*", "", t))
        elif isinstance(x, list):
            for y in x: walk(y, section)
        elif isinstance(x, dict):
            ty = _types(x)
            if "howtosection" in ty:
                sections.append({"name": _clean(x.get("name")), "start": len(steps)})
                walk(x.get("itemListElement") or x.get("steps") or [], x.get("name"))
            else:
                t = x.get("text") or x.get("name") or x.get("description")
                if t: walk(str(t), section, one=True)   # a HowToStep is one step
                elif x.get("itemListElement"): walk(x["itemListElement"], section)
    walk(ins)
    return steps, sections

def _clean_keep_lines(s):
    s = re.sub(r"<\s*(br|/p|/li)[^>]*>", "\n", str(s), flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", s))

def _num(v):
    try: return float(str(v).replace(",", ".").strip())
    except (TypeError, ValueError): return None

def _rating(a):
    """schema.org aggregateRating -> {"rating": value out of 5, "votes": count}."""
    if isinstance(a, list): a = a[0] if a else None
    if not isinstance(a, dict): return {"rating": None, "votes": 0}
    v, best = _num(a.get("ratingValue")), _num(a.get("bestRating")) or 5
    n = _num(a.get("ratingCount")) or _num(a.get("reviewCount")) or 0
    return {"rating": round(v * 5 / best, 2) if v is not None and best else None, "votes": int(n) if v is not None else 0}

def parse_recipe(page_html):
    for block in re.findall(r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", page_html, re.S | re.I):
        try: data = json.loads(block.strip())
        except ValueError:
            try: data = json.loads(re.sub(r"[\x00-\x1f]", " ", block.strip()))
            except ValueError: continue
        r = _find_recipe(data)
        if not r: continue
        ing = r.get("recipeIngredient") or r.get("ingredients") or []
        if isinstance(ing, str): ing = [ing]
        steps, sections = _steps(r.get("recipeInstructions") or [])
        y = r.get("recipeYield")
        if isinstance(y, list): y = next((str(v) for v in y if not str(v).isdigit()), str(y[0]) if y else None)
        out = {"name": _clean(r.get("name")) or None, "image": _img(r.get("image")), **_rating(r.get("aggregateRating")),
               "prep": _dur(r.get("prepTime")), "cook": _dur(r.get("cookTime")), "total": _dur(r.get("totalTime")),
               "yield": _clean(y) if y is not None else None,
               "ingredients": [t for t in (_clean(i) for i in ing) if t], "steps": steps, "sections": sections}
        if out["ingredients"] or out["steps"]: return out
    return None

def _frameable(headers):
    h = {k.lower(): v for k, v in headers.items()}
    if h.get("x-frame-options", "").strip().lower() in ("deny", "sameorigin") or "allow-from" in h.get("x-frame-options", "").lower():
        return False
    m = re.search(r"frame-ancestors([^;]*)", h.get("content-security-policy", ""), re.I)
    return not m or m.group(1).split() == ["*"]

def page_view(url, final, headers, text):
    meta = trafilatura.extract_metadata(text)
    body = trafilatura.extract(text, include_comments=False, include_tables=False, favor_recall=True) or ""
    og = re.search(r"<meta[^>]+property=[\"']og:image[\"'][^>]+content=[\"']([^\"']+)", text, re.I) or \
         re.search(r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+property=[\"']og:image[\"']", text, re.I)
    img = (meta.image if meta and meta.image else None) or (html.unescape(og.group(1)) if og else None)
    return {"title": (meta.title if meta else None) or _domain(final), "image": _img(urllib.parse.urljoin(final, img)) if img else None,
            "text": body[:20000], "url": final, "domain": _domain(final), "frameable": _frameable(headers)}

def open_page(url, timeout=TIMEOUT):
    """-> ("recipe", recipe) or ("page", page view)."""
    final, headers, text = fetch(url, timeout)
    r = parse_recipe(text)
    if r:
        r.update(url=final, domain=_domain(final), frameable=_frameable(headers),
                 image=_img(urllib.parse.urljoin(final, r["image"])) if r["image"] else None)
        return "recipe", r
    return "page", page_view(url, final, headers, text)

def _domain(u):
    return (urllib.parse.urlsplit(u).hostname or "").removeprefix("www.")

# ---------------- search ----------------
# Brave Search (fast, reliable, the user's own paid key) is tried first for plain web search; DuckDuckGo via
# ddgs (free, unofficial, prone to throttling -- see _ddg below) is the fallback if Brave isn't configured or
# fails for any reason, so web search never fully breaks because of one provider.
BRAVE_KEY_FILE = config.data("brave_api_key")
_brave_key_cache = None
def _brave_key():
    global _brave_key_cache
    if _brave_key_cache is None:
        try:
            with open(BRAVE_KEY_FILE, encoding="utf-8") as f: _brave_key_cache = f.read().strip()
        except OSError:
            _brave_key_cache = ""
    return _brave_key_cache

_sc = {}
def _brave_text(query, n):
    """-> normalized results (href/title/body, same shape as _ddg's "text" results) or None if Brave isn't
    configured or the call failed for any reason, so the caller falls back to DuckDuckGo."""
    key = _brave_key()
    if not key: return None
    cache_key = ("brave", query.lower(), n)
    hit = _sc.get(cache_key)
    if hit and time.time() - hit[0] < 600: return hit[1]
    try:
        r = httpx.get("https://api.search.brave.com/res/v1/web/search",
                       headers={"Accept": "application/json", "X-Subscription-Token": key},
                       params={"q": query, "count": min(max(n, 1), 20), "safesearch": "moderate"}, timeout=8)
        if r.status_code != 200: return None
        results = ((r.json().get("web") or {}).get("results")) or []
    except Exception:
        return None
    rs = [{"href": x.get("url", ""), "title": x.get("title", ""), "body": x.get("description", "")} for x in results]
    _sc[cache_key] = (time.time(), rs)
    for k in sorted(_sc, key=lambda k: _sc[k][0])[:-50]: _sc.pop(k)
    return rs

def _text_search(query, n):
    rs = _brave_text(query, n)
    return rs if rs is not None else _ddg("text", query, n)

def _ddg(kind, query, n):
    """ddgs text/videos search, cached 10 min. ddgs raises the same "No results found." for empty results and
    for throttling, so retry once after a pause; then treat it as empty."""
    key = (kind, query.lower(), n)
    hit = _sc.get(key)
    if hit and time.time() - hit[0] < 600: return hit[1]
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException
    for attempt in (0, 1):
        try:
            rs = getattr(DDGS(), kind)(query, safesearch="moderate", max_results=n); break
        except DDGSException as e:
            if attempt == 0: time.sleep(2); continue
            if "no results" in str(e).lower(): rs = []; break
            raise FetchError(f"{'video' if kind == 'videos' else 'web'} search failed") from None
        except Exception:
            raise FetchError(f"{'video' if kind == 'videos' else 'web'} search failed") from None
    _sc[key] = (time.time(), rs)
    for k in sorted(_sc, key=lambda k: _sc[k][0])[:-50]: _sc.pop(k)
    return rs

def _thumb(url):
    try:
        final, _, text = fetch(url)
        r = parse_recipe(text)
        if r and r.get("image"): return _img(urllib.parse.urljoin(final, r["image"]))
        og = re.search(r"<meta[^>]+property=[\"']og:image[\"'][^>]+content=[\"']([^\"']+)", text, re.I) or \
             re.search(r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+property=[\"']og:image[\"']", text, re.I)
        return _img(urllib.parse.urljoin(final, html.unescape(og.group(1)))) if og else None
    except Exception:
        return None

def search(query, recipes=False, n=8):
    q = query.strip() + (" recipe" if recipes and "recipe" not in query.lower() else "")
    rs = _text_search(q, n + 4)
    out, seen = [], set()
    for r in rs:
        u = r.get("href", "")
        if not u.startswith(("http://", "https://")) or u in seen: continue
        seen.add(u)
        out.append({"title": _clean(r.get("title")), "url": u, "domain": _domain(u), "snippet": _clean(r.get("body"))[:300], "thumbnail": None})
        if len(out) >= n: break
    # thumbnails: fetch the top pages in parallel (also warms the cache for opening them); 6 s budget
    with ThreadPoolExecutor(6) as ex:
        futs = [(r, ex.submit(_thumb, r["url"])) for r in out[:6]]
        end = time.time() + 6
        for r, f in futs:
            try: r["thumbnail"] = f.result(timeout=max(0.1, end - time.time()))
            except Exception: pass
    return out

YT_ID = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})")
def videos(query, n=10):
    rs = _ddg("videos", query, n * 2)
    if not rs:   # the video endpoint gets throttled on its own; text search for YouTube links still works then
        rs = [{"content": r.get("href", ""), "title": re.split(r"\s*-\s*YouTube", r.get("title", ""))[0]}
              for r in _text_search(f"{query} site:youtube.com", n * 2)]
    out, seen = [], set()
    for r in rs:
        u = r.get("content") or r.get("embed_url") or ""
        host = _domain(u)
        if host not in ("youtube.com", "m.youtube.com", "youtu.be"): continue
        m = YT_ID.search(u)
        if not m or m.group(1) in seen: continue
        vid = m.group(1); seen.add(vid)
        out.append({"id": vid, "title": _clean(r.get("title")), "channel": _clean(r.get("uploader") or r.get("publisher")),
                    "duration": _clean(r.get("duration")) or None, "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "embed": f"https://www.youtube-nocookie.com/embed/{vid}?autoplay=1&rel=0&enablejsapi=1"})
        if len(out) >= n: break
    return out

# ---------------- recipes: preferred sites, ranked by rating ----------------
PREFS_FILE = config.data("nav_prefs.json")
DEFAULT_PREFS = {"recipe_sites": config.C["recipe_sites"], "min_votes": 30, "prior_mean": 4.0, "prior_votes": 20,
                 "fallback_sites": ["allrecipes.com", "bbcgoodfood.com"]}
# recipe-page URL shapes for known sites (anything else: any page on the site that has Recipe data)
RECIPE_URL = {"marmiton.org": r"/recettes/recette_", "allrecipes.com": r"/recipe/\d+", "750g.com": r"-r\d+\.htm$",
              "cuisineaz.com": r"/recettes/[^/]+-\d+\.aspx", "bbcgoodfood.com": r"/recipes/(?!collection|category)[^/]+$",
              "journaldesfemmes.fr": r"/recette/", "seriouseats.com": r"-recipe"}
SITE_ALIASES = {"marmiton": "marmiton.org", "allrecipes": "allrecipes.com", "all recipes": "allrecipes.com", "750g": "750g.com",
                "750 grammes": "750g.com", "cuisineaz": "cuisineaz.com", "cuisine az": "cuisineaz.com", "bbc good food": "bbcgoodfood.com",
                "good food": "bbcgoodfood.com", "journal des femmes": "cuisine.journaldesfemmes.fr", "serious eats": "seriouseats.com"}
# sites whose recipes are written in French: dish names are translated before searching them
FRENCH_SITES = {"marmiton.org", "750g.com", "cuisineaz.com", "cuisine.journaldesfemmes.fr", "journaldesfemmes.fr", "ptitchef.com",
                "cuisineactuelle.fr", "hervecuisine.com", "chefsimon.com", "ricardocuisine.com", "papillesetpupilles.fr"}
def is_french(domain):
    return domain in FRENCH_SITES or domain.endswith(".fr")

# common dishes, English -> the name French recipe sites use (anything else goes to the LLM, cached)
FR_DISHES = {
 "lasagna": "lasagnes", "lasagne": "lasagnes", "crepes": "crêpes", "crepe": "crêpes", "pancakes": "pancakes", "waffles": "gaufres",
 "french toast": "pain perdu", "chocolate cake": "gâteau au chocolat", "chocolate mousse": "mousse au chocolat",
 "apple pie": "tarte aux pommes", "apple tart": "tarte aux pommes", "lemon tart": "tarte au citron", "lemon meringue pie": "tarte au citron meringuée",
 "strawberry tart": "tarte aux fraises", "cheesecake": "cheesecake", "carrot cake": "carrot cake", "banana bread": "banana bread",
 "brownies": "brownies", "cookies": "cookies", "chocolate chip cookies": "cookies aux pépites de chocolat", "muffins": "muffins",
 "madeleines": "madeleines", "creme brulee": "crème brûlée", "chocolate fondant": "fondant au chocolat", "lava cake": "fondant au chocolat",
 "rice pudding": "riz au lait", "custard": "crème anglaise", "profiteroles": "profiteroles", "eclairs": "éclairs", "macarons": "macarons",
 "tiramisu": "tiramisu", "panna cotta": "panna cotta", "clafoutis": "clafoutis", "cherry clafoutis": "clafoutis aux cerises",
 "bread": "pain", "pizza": "pizza", "pizza dough": "pâte à pizza", "pie crust": "pâte brisée", "shortcrust pastry": "pâte brisée",
 "puff pastry": "pâte feuilletée", "quiche": "quiche", "quiche lorraine": "quiche lorraine", "onion soup": "soupe à l'oignon",
 "french onion soup": "soupe à l'oignon", "pumpkin soup": "soupe de potiron", "vegetable soup": "soupe de légumes", "leek soup": "soupe de poireaux",
 "tomato soup": "soupe de tomates", "gazpacho": "gaspacho", "omelette": "omelette", "omelet": "omelette", "scrambled eggs": "œufs brouillés",
 "boiled egg": "œuf à la coque", "deviled eggs": "œufs mimosa", "salad": "salade", "caesar salad": "salade césar", "potato salad": "salade de pommes de terre",
 "nicoise salad": "salade niçoise", "coleslaw": "coleslaw", "mashed potatoes": "purée de pommes de terre", "french fries": "frites",
 "fries": "frites", "potato gratin": "gratin dauphinois", "roast potatoes": "pommes de terre rôties", "ratatouille": "ratatouille",
 "roast chicken": "poulet rôti", "chicken curry": "curry de poulet", "chicken tikka masala": "poulet tikka masala", "butter chicken": "butter chicken",
 "chicken stew": "ragoût de poulet", "chicken soup": "soupe de poulet", "coq au vin": "coq au vin", "duck breast": "magret de canard",
 "beef stew": "bœuf bourguignon", "beef bourguignon": "bœuf bourguignon", "beef burgundy": "bœuf bourguignon", "pot roast": "pot-au-feu",
 "beef wellington": "bœuf Wellington", "meatballs": "boulettes de viande", "meatloaf": "pain de viande", "shepherd's pie": "hachis parmentier",
 "shepherds pie": "hachis parmentier", "cottage pie": "hachis parmentier", "chili con carne": "chili con carne", "chili": "chili con carne",
 "burger": "burger", "hamburger": "hamburger", "steak": "steak", "pork chops": "côtes de porc", "roast pork": "rôti de porc",
 "pulled pork": "porc effiloché", "lamb stew": "navarin d'agneau", "leg of lamb": "gigot d'agneau", "sausages": "saucisses",
 "spaghetti bolognese": "spaghetti bolognaise", "bolognese": "sauce bolognaise", "carbonara": "pâtes à la carbonara",
 "spaghetti carbonara": "spaghetti à la carbonara", "mac and cheese": "macaroni au fromage", "macaroni and cheese": "macaroni au fromage",
 "pasta salad": "salade de pâtes", "pesto": "pesto", "risotto": "risotto", "mushroom risotto": "risotto aux champignons", "paella": "paella",
 "fried rice": "riz cantonais", "couscous": "couscous", "tagine": "tajine", "curry": "curry", "dal": "dahl de lentilles", "lentil soup": "soupe de lentilles",
 "falafel": "falafels", "hummus": "houmous", "guacamole": "guacamole", "tacos": "tacos", "fajitas": "fajitas", "enchiladas": "enchiladas",
 "sushi": "sushi", "ramen": "ramen", "pad thai": "pad thaï", "spring rolls": "nems", "dumplings": "raviolis chinois",
 "fish and chips": "fish and chips", "salmon": "saumon", "baked salmon": "saumon au four", "mussels": "moules marinières",
 "moules marinieres": "moules marinières", "fish pie": "parmentier de poisson", "bouillabaisse": "bouillabaisse", "shrimp": "crevettes",
 "prawns": "crevettes", "croque monsieur": "croque-monsieur", "grilled cheese": "croque-monsieur", "cheese souffle": "soufflé au fromage",
 "souffle": "soufflé", "fondue": "fondue savoyarde", "raclette": "raclette", "tartiflette": "tartiflette", "cassoulet": "cassoulet",
 "stuffed peppers": "poivrons farcis", "stuffed tomatoes": "tomates farcies", "zucchini gratin": "gratin de courgettes",
 "cauliflower gratin": "gratin de chou-fleur", "vegetable gratin": "gratin de légumes", "chicken pie": "tourte au poulet", "jam": "confiture",
 "pancake batter": "pâte à crêpes", "crepe batter": "pâte à crêpes", "hot chocolate": "chocolat chaud", "smoothie": "smoothie", "lemonade": "citronnade"}
FRENCH_HINT = {"de", "du", "des", "au", "aux", "a", "la", "le", "les", "en", "et", "l", "d", "facon"}
_fr_cache = {}
STOP = set("""a à au aux avec de des du d en et la le les l un une pour sur facon façon maison facile rapide simple recette recettes
 the of with and or for in on recipe recipes easy quick simple best homemade classic perfect ultimate my""".split())

def prefs():
    """Hand-editable; read on every request. Created with the defaults if missing; missing keys use the defaults."""
    try:
        with open(PREFS_FILE) as f: p = json.load(f)
    except FileNotFoundError:
        with open(PREFS_FILE, "w") as f: json.dump(DEFAULT_PREFS, f, indent=2)
        p = DEFAULT_PREFS
    except ValueError:
        p = DEFAULT_PREFS
    sites = [str(x).strip().lower().removeprefix("www.") for x in p.get("recipe_sites", []) if str(x).strip()]
    def num(k, lo, hi):
        try: return max(lo, min(hi, float(p.get(k, DEFAULT_PREFS[k]))))
        except (TypeError, ValueError): return DEFAULT_PREFS[k]
    fb = [str(x).strip().lower().removeprefix("www.") for x in p.get("fallback_sites", DEFAULT_PREFS["fallback_sites"]) if str(x).strip()]
    return {"recipe_sites": sites or DEFAULT_PREFS["recipe_sites"], "fallback_sites": fb, "min_votes": int(num("min_votes", 0, 100000)),
            "prior_mean": num("prior_mean", 0, 5), "prior_votes": num("prior_votes", 0, 100000)}

def to_french(dish_name):
    """English dish name -> French (dictionary, then the local LLM, cached). French names come back unchanged."""
    k = _fold(dish_name)
    k = re.sub(r"^(?:a|an|some|the)\s+", "", k)
    for c in (k, k.rstrip("s"), k + "s"):
        if c in FR_DISHES: return FR_DISHES[c]
    if re.search(r"[À-ÿœ]", dish_name) or set(k.split()) & FRENCH_HINT or k in {_fold(v) for v in FR_DISHES.values()}:
        return dish_name
    if k in _fr_cache: return _fr_cache[k]
    fr = dish_name
    try:
        shots = []
        for en, f in [("apple crumble", "crumble aux pommes"), ("beef stew with carrots", "bœuf aux carottes"), ("chicken curry", "curry de poulet"),
                      ("blueberry muffins", "muffins aux myrtilles"), ("orange cake", "gâteau à l'orange"), ("lemon loaf cake", "cake au citron")]:
            shots += [{"role": "user", "content": en}, {"role": "assistant", "content": json.dumps({"fr": f})}]
        r = httpx.post(config.service("ollama") + "/api/chat", timeout=15, json={
            "model": "llama3.2:3b", "stream": False, "keep_alive": "15m", "options": {"temperature": 0, "num_predict": 40},
            "format": {"type": "object", "required": ["fr"], "properties": {"fr": {"type": "string"}}},
            "messages": [{"role": "system", "content": "Translate the dish name into the name a French recipe website would use. "
                          "Only the dish name, in French. Reply with JSON."}] + shots + [{"role": "user", "content": dish_name}]}).json()
        fr = str(json.loads(r["message"]["content"]).get("fr") or "").strip()[:80] or dish_name
    except Exception:
        pass
    _fr_cache[k] = fr
    return fr

def _fold(s):
    return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()).strip()

def main_words(query):
    return [w for w in _fold(query).split() if w not in STOP and len(w) > 1]

def title_matches(query, title):
    """query: one name or a list of names (original + French); the title must contain all main words of one of them."""
    tw = {w.rstrip("sx") for w in _fold(title).split()}
    names = query if isinstance(query, (list, tuple)) else [query]
    return any(main_words(q) and all(w.rstrip("sx") in tw for w in main_words(q)) for q in names)

def bayes(rating, votes, pr=None):
    pr = pr or prefs()
    m, c = pr["prior_mean"], pr["prior_votes"]
    return (m * c + (rating or 0) * votes) / (c + votes) if rating is not None else m

def split_site(query):
    """"gratin dauphinois sur 750g" -> ("gratin dauphinois", "750g.com"); no site named -> (query, None)."""
    m = re.match(r"^(.*?)\s+(?:on|from|sur|chez|depuis)\s+(?:the\s+|le\s+site\s+|site\s+)?([\w][\w .'-]*?)\s*$", query.strip(), re.I)
    if m:
        name = m.group(2).lower().strip()
        if name in SITE_ALIASES: return m.group(1), SITE_ALIASES[name]
        if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name): return m.group(1), name.removeprefix("www.")
    return query, None

def _is_recipe_url(url, site):
    if site and not (_domain(url) == site or _domain(url).endswith("." + site)): return False
    pat = next((p for d, p in RECIPE_URL.items() if _domain(url) == d or _domain(url).endswith("." + d)), None)
    path = urllib.parse.urlsplit(url).path
    return bool(re.search(pat, path)) if pat else path.strip("/") != ""

def _candidates(query, urls):
    """Fetch up to 5 recipe pages in parallel (6 s each) -> (ranked usable candidates, fetch errors).
    query: a name or a list of names (the title must match one of them)."""
    pr = prefs()
    def one(i, u):
        try:
            mode, p = open_page(u, timeout=6)
        except FetchError as e:
            return {"rank": i, "url": u, "error": str(e)}
        if mode != "recipe" or not (p["ingredients"] or p["steps"]):
            return {"rank": i, "url": u, "error": "no recipe data"}
        return {"rank": i, "url": p["url"], "recipe": p, "title_ok": title_matches(query, p["name"] or ""),
                "score": round(bayes(p["rating"], p["votes"], pr), 3), "trusted": p["votes"] >= pr["min_votes"]}
    with ThreadPoolExecutor(5) as ex:
        res = list(ex.map(lambda a: one(*a), enumerate(urls[:5])))
    good = sorted([c for c in res if "recipe" in c], key=lambda c: (not c["title_ok"], not c["trusted"], -c["score"], c["rank"]))
    return good, [c for c in res if "error" in c]

def _summary(c):
    p = c["recipe"]
    return {"title": p["name"], "url": p["url"], "domain": p["domain"], "image": p["image"], "rating": p["rating"],
            "votes": p["votes"], "score": c["score"], "title_ok": c["title_ok"], "trusted": c["trusted"]}

SITE_NAMES = {"marmiton.org": "Marmiton", "allrecipes.com": "Allrecipes", "750g.com": "750g", "cuisineaz.com": "CuisineAZ",
              "bbcgoodfood.com": "BBC Good Food", "cuisine.journaldesfemmes.fr": "Journal des Femmes", "seriouseats.com": "Serious Eats",
              "cooking.nytimes.com": "NYT Cooking"}
def site_name(domain):
    return SITE_NAMES.get(domain) or domain.split(".")[-2 if domain.count(".") else 0].capitalize()

def site_domain(name):
    """Spoken site name ("750g", "Allrecipes", "bbcgoodfood.com") -> domain, or None."""
    n = (name or "").strip().lower().removeprefix("www.")
    if not n: return None
    if n in SITE_ALIASES: return SITE_ALIASES[n]
    if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", n): return n
    return next((d for d in RECIPE_URL if d.split(".")[0] == n.replace(" ", "")), None)

def dish(name):
    """Spoken dish name: drop marketing tails like "Crêpes : la meilleure recette"."""
    n = re.split(r"\s+[:|–-]\s+(?=.*\b(?:recette|recipe|meilleure|best)\b)", name or "", maxsplit=1, flags=re.I)[0]
    return n.strip() or (name or "the recipe")

def _rated(p, asked=None):
    """"Opening Crêpes, 4.7 from 1,270 votes on Marmiton." With a translated search, the user's own words come first."""
    name, site = dish(p["name"]), site_name(p["domain"])
    head = f"Opening {asked} on {site}: {name}" if asked and _fold(asked) not in _fold(name) else f"Opening {name}"
    tail = "" if head.endswith(site) or " on " in head else f" on {site}"
    if p["rating"] is None or not p["votes"]: return f"{head}{tail}, no ratings yet"
    return f"{head}, {p['rating']:.1f} from {p['votes']:,} votes{tail}"

def _site_urls(names, st):
    """Search the site for each name; interleave the hits (French name first), keep recipe-page URLs."""
    lists = []
    for n in names:
        rs = _ddg("text", f"{n} site:{st}", 15)
        lists.append([r for r in rs if _is_recipe_url(r.get("href", ""), st)])
    out, seen = [], set()
    for k in range(max((len(l) for l in lists), default=0)):
        for l in lists:
            if k < len(l) and l[k]["href"] not in seen: seen.add(l[k]["href"]); out.append(l[k])
    return out

def _pick(best, pool, msg):
    p = dict(best["recipe"])
    rest = sorted([c for c in pool if c["recipe"]["url"] != p["url"]], key=lambda c: (not c["title_ok"], not c["trusted"], -c["score"]))
    p["others"] = [_summary(c) for c in rest[:8]]
    return "recipe", p, msg

def find_recipe(query, site=None):
    """Plain recipe request: open the best-rated matching recipe. A rating counts only with at least
    min_votes votes; otherwise widen to the next preferred site, then the web. French sites are searched
    with the French dish name too. -> (mode, payload, sentence). Never invents content."""
    original, named = split_site(query)
    pr = prefs()
    sites = [site or named] if (site or named) else pr["recipe_sites"]
    pool, tried, seen = [], [], set()
    for st in sites:
        names = [original]
        if is_french(st):
            fr = to_french(original)
            if _fold(fr) != _fold(original): names = [fr, original]
        rs = _site_urls(names, st)
        urls = [r["href"] for r in rs]
        good, bad = _candidates(names, urls)
        tried.append(st)
        good = [c for c in good if c["recipe"]["url"] not in seen]; seen |= {c["recipe"]["url"] for c in good}
        pool += good
        ok = [c for c in good if c["title_ok"] and c["trusted"]]
        if ok:
            return _pick(ok[0], pool, _rated(ok[0]["recipe"], original) + ".")
        blocked = [e for e in bad if e["error"] != "no recipe data"]
        if urls and not good and blocked and len(sites) == 1:   # the only site refuses us: link cards, invent nothing
            cards = [{"title": _clean(r.get("title")), "url": r["href"], "domain": _domain(r["href"]), "snippet": _clean(r.get("body"))[:300],
                      "thumbnail": None} for r in rs]
            return "results", {"kind": "recipes", "query": original, "results": cards}, \
                   f"{site_name(st)} won't let me open its pages ({blocked[0]['error']}), so here are its recipes as links."
    # nothing with enough votes on the preferred site(s): widen to a general web search, same rules
    where = " or ".join(site_name(t) for t in tried)
    rs = search(original, recipes=True)
    urls = [r["url"] for r in rs if "wikipedia.org" not in r["domain"] and r["url"] not in seen]
    if len(urls) < 3:   # DuckDuckGo sometimes answers with almost nothing; site searches hold up better
        for st in pr["fallback_sites"]:
            if st in tried: continue
            urls += [r["href"] for r in _site_urls([original], st) if r["href"] not in seen and r["href"] not in urls][:3]
    good, bad = _candidates([original], urls[:6])
    pool += good
    ok = [c for c in good if c["title_ok"] and c["trusted"]]
    if ok:
        return _pick(ok[0], pool, f"Nothing well rated on {where}, so I searched the web. {_rated(ok[0]['recipe'], original)}.")
    # nothing qualifies anywhere: the best of what we have, and say so
    cands = sorted([c for c in pool if c["title_ok"]] or pool, key=lambda c: (-c["score"], -c["recipe"]["votes"]))
    if cands:
        p = cands[0]["recipe"]
        why = "it has no ratings yet" if not p["votes"] else f"only {p['votes']:,} {'person has' if p['votes'] == 1 else 'people have'} rated it"
        return _pick(cands[0], pool, f"{_rated(p, original)}. Careful: {why}, and I found nothing better rated.")
    blocked = [e for e in bad if e["error"] != "no recipe data"]
    why = f" (for example: {blocked[0]['error']})" if blocked else ""
    if rs:
        return "results", {"kind": "recipes", "query": original, "results": rs}, \
               f"I couldn't open the recipe pages{why}, so here are the links."
    return None, None, f'I found no recipes for "{original}".'

# ---------------- navigator state ----------------
L = threading.Lock()
NAV = {"mode": "none", "payload": None, "step": 0, "rev": 0}
_hist = []          # previous (mode, payload, step) for "back", max 5

def state():
    with L: return dict(NAV)

def _set(mode, payload, step=0, push=True):
    with L:
        if push and NAV["mode"] != "none": _hist.append((NAV["mode"], NAV["payload"], NAV["step"])); del _hist[:-5]
        NAV.update(mode=mode, payload=payload, step=step); NAV["rev"] += 1

def _results():
    with L:
        p = NAV["payload"] or {}
        if NAV["mode"] == "results": return p.get("kind"), p.get("results", [])
        if NAV["mode"] == "video": return "videos", p.get("results", [])
        if _hist:
            for m, hp, _ in reversed(_hist):
                if m in ("results", "video"): return (hp.get("kind") if m == "results" else "videos"), hp.get("results", [])
    return None, []

def command(cmd, query="", index=None, url="", site=None):
    """Run a navigator command -> short sentence (for chat/voice)."""
    cmd = (cmd or "").lower(); query = (query or "").strip()[:200]
    cmd = {"search_recipes": "recipe", "search_video": "video"}.get(cmd, cmd)   # older names
    if cmd == "recipe":   # plain recipe request: open the best one directly
        if not query: return "Which recipe should I look for?"
        mode, p, say = find_recipe(query, site)
        if mode: _set(mode, p)
        return say
    if cmd == "search_web":
        if not query: return "What should I look for?"
        rs = search(query)
        if not rs: return f'I found nothing for "{query}".'
        _set("results", {"kind": "web", "query": query, "results": rs})
        return f'Here {"is" if len(rs) == 1 else "are"} {len(rs)} result{"s" if len(rs) != 1 else ""} for "{query}".'
    if cmd == "video":
        if not query: return "Which video should I look for?"
        vs = videos(query)
        if not vs: return f'I found no YouTube videos for "{query}".'
        _set("video", {"query": query, "results": vs, "index": 0, "video": vs[0]}); _pause_music()
        return f"Playing {vs[0]['title']}."
    if cmd == "open_result" and NAV["mode"] == "recipe":   # one of the "other recipes"
        with L: cur = NAV["payload"]
        others = cur.get("others") or []
        try: i = int(index)
        except (TypeError, ValueError): return "Which one? Say a number."
        if not 0 <= i < len(others): return f"There is no other recipe number {i + 1}."
        mode, p = open_page(others[i]["url"])
        if mode != "recipe": return "That page has no recipe I can read."
        me = {"title": cur["name"], "url": cur["url"], "domain": cur["domain"], "image": cur["image"], "rating": cur["rating"],
              "votes": cur["votes"], "score": round(bayes(cur["rating"], cur["votes"]), 3), "title_ok": True,
              "trusted": cur["votes"] >= prefs()["min_votes"]}
        p["others"] = [me] + [o for j, o in enumerate(others) if j != i]
        _set("recipe", p)
        return _rated(p) + "."
    if cmd in ("open_result", "play_video"):
        kind, rs = _results()
        try: i = int(index)
        except (TypeError, ValueError): return "Which one? Say a number."
        if i < 0 or i >= len(rs): return f"There is no result number {i + 1}."
        if kind == "videos" or cmd == "play_video":
            if kind != "videos": return "Those results aren't videos."
            with L: q = (NAV["payload"] or {}).get("query", "")
            _set("video", {"query": q, "results": rs, "index": i, "video": rs[i]}, push=NAV["mode"] != "video"); _pause_music()
            return f"Playing {rs[i]['title']}."
        return _open(rs[i]["url"])
    if cmd == "open_url":
        if not url: return "Which link?"
        return _open(url)
    if cmd == "goto_step":   # tapping a step on the dashboard
        with L:
            if NAV["mode"] != "recipe": return "There is no recipe open."
            steps = NAV["payload"]["steps"]
            try: i = int(index)
            except (TypeError, ValueError): return "Which step?"
            if not 0 <= i < len(steps): return f"There is no step {i + 1}."
            NAV["step"] = i; NAV["rev"] += 1
            return f"Step {i + 1}: {steps[i]}"
    if cmd == "video_ctl":   # applied by the dashboard through the YouTube iframe API
        action = query.lower()
        if action not in VIDEO_CTL: return "I can pause or play the video, or turn it up or down."
        with L:
            if NAV["mode"] != "video": return "There is no video playing."
            p = dict(NAV["payload"]); seq = (p.get("ctl") or {}).get("seq", 0) + 1
            p["ctl"] = {"cmd": action, "seq": seq}; NAV["payload"] = p; NAV["rev"] += 1
        return VIDEO_CTL[action]
    if cmd in ("next_video", "prev_video"):
        with L:
            if NAV["mode"] != "video": return "There is no video playing."
            p = NAV["payload"]
        i = p["index"] + (1 if cmd == "next_video" else -1)
        if not 0 <= i < len(p["results"]): return "That was the last video." if i > 0 else "This is the first video."
        _set("video", {**p, "index": i, "video": p["results"][i], "ctl": None}, push=False)
        return f"Playing {p['results'][i]['title']}."
    if cmd in ("next_step", "prev_step"):
        with L:
            if NAV["mode"] != "recipe": return "There is no recipe open."
            steps = NAV["payload"]["steps"]
            if not steps: return "This recipe has no steps."
            NAV["step"] = max(0, min(len(steps) - 1, NAV["step"] + (1 if cmd == "next_step" else -1))); NAV["rev"] += 1
            return f"Step {NAV['step'] + 1}: {steps[NAV['step']]}"
    if cmd in ("read_ingredients", "read_steps"):
        with L:
            if NAV["mode"] != "recipe": return "There is no recipe open."
            p = NAV["payload"]
        if cmd == "read_ingredients":
            if not p["ingredients"]: return "This recipe lists no ingredients."
            return f"You need {len(p['ingredients'])} ingredients: " + "; ".join(p["ingredients"]) + "."
        if not p["steps"]: return "This recipe has no steps."
        out, n = [], 0
        for k, st in enumerate(p["steps"]):
            line = f"Step {k + 1}: {st}"
            if out and n + len(line) > 1500:
                out.append(f"That's {k} of {len(p['steps'])} steps. Say next step to go on from there.")
                with L: NAV["step"] = k - 1; NAV["rev"] += 1
                break
            out.append(line); n += len(line)
        return " ".join(out)
    if cmd == "back":
        with L:
            if not _hist: NAV.update(mode="none", payload=None, step=0); NAV["rev"] += 1; return "Closed."
            m, p, s = _hist.pop(); NAV.update(mode=m, payload=p, step=s); NAV["rev"] += 1
            return "Back."
    if cmd == "close":
        with L: _hist.clear(); NAV.update(mode="none", payload=None, step=0); NAV["rev"] += 1
        return "Closed."
    raise HTTPException(400, "unknown navigator command")

VIDEO_CTL = {"pause": "Paused the video.", "play": "Playing the video.", "volume_down": "Video volume down.",
             "volume_up": "Video volume up.", "mute": "Video muted.", "unmute": "Video sound on."}

def _pause_music():
    """A video plays with sound, so pause Navidrome (the dashboard follows the music state)."""
    try:
        import music
        if music.state()["playing"]: music.command("pause")
    except Exception:
        pass

def _open(url):
    mode, p = open_page(url)
    _set(mode, p)
    if mode == "recipe":
        return f"Here's {p['name'] or 'the recipe'}: {len(p['ingredients'])} ingredients and {len(p['steps'])} steps."
    return f"Here's the page from {p['domain']}."

@router.get("/nav/state")
def nav_state():
    return state()

@router.post("/nav/cmd")
def nav_cmd(body: dict):
    try:
        say = command(body.get("cmd"), body.get("query", ""), body.get("index"), body.get("url", ""), site_domain(body.get("site") or ""))
    except FetchError as e:
        raise HTTPException(502, str(e))
    return {"say": say, "state": state()}
