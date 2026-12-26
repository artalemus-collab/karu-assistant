"""Tests for nav.py's web search: Brave Search (the user's own paid key) tried first, falling back to
DuckDuckGo (ddgs) if Brave isn't configured or fails. Runs against the real APIs -- no mock exists at this
level, same live-network approach test_ytbrowse.py already uses.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_nav_search.py
"""
import sys
import nav

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

def reset_key_cache():
    nav._brave_key_cache = None   # re-reads brave_api_key from disk next call

# ---------------- Brave is actually configured and working ----------------
scenario("_brave_key(): the configured key is read from disk")
reset_key_cache()
key = nav._brave_key()
check("a non-empty key is configured", bool(key), "brave_api_key missing or empty -- is it set up?")

scenario("_brave_text(): a real query returns normalized results (href/title/body)")
reset_key_cache()
rs = nav._brave_text("capital of France", 5)
check("Brave returned results (not None/empty)", rs, rs)
if rs:
    r0 = rs[0]
    check("results have the expected shape (href/title/body)", {"href", "title", "body"} <= set(r0), r0)
    check("href looks like a real URL", r0["href"].startswith(("http://", "https://")), r0["href"])

scenario("_brave_text(): cached for repeat queries within the TTL (no second network call needed)")
reset_key_cache()
rs1 = nav._brave_text("a fairly unique test query about pizza toppings", 5)
cache_key = ("brave", "a fairly unique test query about pizza toppings", 5)
check("the result landed in the shared search cache", cache_key in nav._sc)

# ---------------- fallback: Brave unavailable/misconfigured -> DuckDuckGo still answers ----------------
scenario("_text_search(): an invalid/missing Brave key falls back to DuckDuckGo instead of failing")
nav._brave_key_cache = "this-is-not-a-real-key"
rs = nav._text_search("capital of France", 5)
check("still got real results via the DDG fallback", rs, rs)
if rs:
    check("fallback results also have the expected shape", {"href", "title", "body"} <= set(rs[0]), rs[0])
reset_key_cache()

scenario("_brave_text(): no key configured at all -> returns None (caller falls back), doesn't raise")
nav._brave_key_cache = ""
rs = nav._brave_text("anything", 5)
check("returns None when unconfigured (not an exception, not an empty-list false negative)", rs is None, rs)
reset_key_cache()

# ---------------- the full search() pipeline, as intent.py's web_search action actually calls it ----------------
scenario("search(): end-to-end real query, well-formed results")
rs = nav.search("best pizza toppings")
check("got a non-empty result list", rs, rs)
if rs:
    r0 = rs[0]
    check("result has title/url/domain/snippet", {"title", "url", "domain", "snippet"} <= set(r0), r0)
    check("url is absolute", r0["url"].startswith(("http://", "https://")), r0["url"])
    check("no duplicate URLs", len({r["url"] for r in rs}) == len(rs))

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
