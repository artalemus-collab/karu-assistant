import httpx, trafilatura
import config
import live
from ddgs import DDGS

OLLAMA = config.service("ollama")
MODEL = "qwen3.5:4b"
SYSTEM = ("You are a careful research assistant. Use web_search to find sources and read_page "
          "to read the best ones (read at least 2 before answering). Answer only from what you "
          "read. State uncertainty and disagreements between sources. Be concise. Do not "
          "write URLs yourself; sources are appended automatically.")
TOOLS = [
 {"type":"function","function":{"name":"web_search","description":"Search the web",
  "parameters":{"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}}},
 {"type":"function","function":{"name":"read_page","description":"Read a web page as text",
  "parameters":{"type":"object","properties":{"url":{"type":"string"}},"required":["url"]}}},
]

def run_tool(name, args, visited):
    try:
        if name == "web_search":
            rs = DDGS().text(args["query"], max_results=5)
            return "\n".join(f"{r['title']} | {r['href']} | {r['body'][:200]}" for r in rs) or "no results"
        if name == "read_page":
            url = args["url"]
            txt = trafilatura.extract(trafilatura.fetch_url(url) or "")
            if not txt: return "could not read page"
            if url not in visited: visited.append(url)
            return txt[:4000]
        return "unknown tool"
    except Exception as e:
        return f"tool error: {e}"

def chat(msgs, tools=None):
    body = {"model": MODEL, "messages": msgs, "stream": False, "think": False, "keep_alive": "10m"}
    if tools: body["tools"] = tools
    live.wait()   # (the owner talking to Karu goes first)
    return httpx.post(OLLAMA + "/api/chat", json=body, timeout=900).json()["message"]

def research(payload, progress):
    msgs = [{"role":"system","content":SYSTEM}, {"role":"user","content":payload["question"]}]
    visited = []
    for step in range(8):
        progress(f"step {step+1}/8: thinking")
        m = chat(msgs, TOOLS); msgs.append(m)
        calls = m.get("tool_calls")
        if not calls:
            return {"answer": m.get("content",""), "sources": visited, "steps": step+1}
        for c in calls:
            n, a = c["function"]["name"], c["function"]["arguments"]
            progress(f"step {step+1}/8: {n} {str(list(a.values())[:1])[:60]}")
            msgs.append({"role":"tool","tool_name":n,"content":run_tool(n, a, visited)})
    msgs.append({"role":"user","content":"Stop searching. Write the final answer now from what you read."})
    return {"answer": chat(msgs).get("content",""), "sources": visited, "steps": 8}

def research(payload, progress, min_reads=2):
    msgs = [{"role":"system","content":SYSTEM}, {"role":"user","content":payload["question"]}]
    visited, nudges = [], 0
    for step in range(10):
        progress(f"step {step+1}/10: thinking ({len(visited)} pages read)")
        m = chat(msgs, TOOLS); msgs.append(m)
        calls = m.get("tool_calls")
        if not calls:
            if len(visited) < min_reads and nudges < 2:
                nudges += 1
                msgs.append({"role":"user","content":f"You have read {len(visited)} page(s). Use read_page on at least {min_reads} different pages from your search results before answering."})
                continue
            return {"answer": m.get("content",""), "sources": visited, "steps": step+1}
        for c in calls:
            n, a = c["function"]["name"], c["function"]["arguments"]
            progress(f"step {step+1}/10: {n} {str(list(a.values())[:1])[:60]}")
            msgs.append({"role":"tool","tool_name":n,"content":run_tool(n, a, visited)})
    msgs.append({"role":"user","content":"Stop searching. Write the final answer now from what you read."})
    return {"answer": chat(msgs).get("content",""), "sources": visited, "steps": 10}

SYSTEM = SYSTEM + (" Never describe something planned, proposed or under construction as existing. "
    "If two sources disagree, or a figure appears in only one source, say so explicitly. "
    "If the question is ambiguous (e.g. a name with several meanings), answer each meaning briefly.")

_research_v2 = research
def research(payload, progress):
    global MODEL
    MODEL = payload.get("model") or "qwen3.5:4b"
    return _research_v2(payload, progress)
