import os, re, json, time, subprocess, httpx
import config
import live

OLLAMA = config.service("ollama")
ROOT = config.root("workspaces")
HEALTH = config.root("health")

def _chat(model, msgs, tools=None):
    body = {"model": model, "messages": msgs, "stream": False, "think": False, "keep_alive": "15m"}
    if tools: body["tools"] = tools
    live.wait()   # (the owner talking to Karu goes first)
    r = httpx.post(OLLAMA + "/api/chat", json=body, timeout=1500).json()
    if "message" not in r:
        raise RuntimeError("Ollama: " + str(r.get("error", r))[:300])
    return r["message"]

def _fn(name, desc, props, req):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}}

CODE_TOOLS = [
  _fn("list_files", "List files in the project folder", {}, []),
  _fn("read_file", "Read a file", {"path": {"type": "string"}}, ["path"]),
  _fn("write_file", "Create or overwrite a file", {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
  _fn("run", "Run a shell command in an isolated container (Python 3.13 standard library only, no internet, 60 s limit)", {"command": {"type": "string"}}, ["command"]),
]
CODE_SYS = ("You are a careful coding agent working in one project folder. Tools: list_files, read_file, write_file, run. "
  "Write small, working code, run it to test it, read errors and fix them. The run tool uses an isolated container with Python's "
  "standard library only and no internet, so do not rely on pip packages or the network. Before finishing, run the code and check "
  "the output matches what was asked. Finish with a short summary: what you built, how to run it, and anything that failed or is "
  "unverified. Never claim success unless a run proved it.")

def _p(ws, rel):
    full = os.path.realpath(os.path.join(ws, rel))
    if not (full == ws or full.startswith(ws + os.sep)):
        raise ValueError("path outside project")
    return full

def _run(ws, cmd):
    argv = ["docker", "run", "--rm", "--network", "none", "--memory", "1g", "--cpus", "2", "--pids-limit", "128",
            "--read-only", "--tmpfs", "/tmp", "-u", "1000:1000", "-v", f"{ws}:/work", "-w", "/work",
            "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", "python:3.13-slim", "timeout", "60", "bash", "-c", cmd]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=100)
        return f"exit {p.returncode}\n" + (p.stdout + p.stderr)[-3000:]
    except subprocess.TimeoutExpired:
        return "timed out"

def _tool(ws, name, a, log):
    try:
        if name == "list_files":
            out = []
            for d, _, fs in os.walk(ws):
                for f in fs: out.append(os.path.relpath(os.path.join(d, f), ws))
            return "\n".join(sorted(out)[:100]) or "(empty)"
        if name == "read_file":
            return open(_p(ws, a["path"]), errors="replace").read()[:6000]
        if name == "write_file":
            path = _p(ws, a["path"]); os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").write(a["content"]); return f"wrote {len(a['content'])} chars to {a['path']}"
        if name == "run":
            out = _run(ws, a["command"]); log.append("$ " + a["command"] + "\n" + out); return out
        return "unknown tool"
    except Exception as e:
        return f"error: {e}"

def _collect(ws):
    files = {}
    for d, _, fs in os.walk(ws):
        for f in sorted(fs):
            if len(files) >= 8: return files
            try: files[os.path.relpath(os.path.join(d, f), ws)] = open(os.path.join(d, f)).read()[:6000]
            except Exception: pass
    return files

def code(payload, progress):
    model = payload.get("model") or "qwen2.5-coder:7b"
    proj = re.sub(r"[^A-Za-z0-9_-]+", "-", payload.get("project") or "").strip("-")[:40] or time.strftime("task-%Y%m%d-%H%M%S")
    ws = os.path.realpath(os.path.join(ROOT, proj)); os.makedirs(ws, exist_ok=True)
    msgs = [{"role": "system", "content": CODE_SYS}, {"role": "user", "content": payload["question"]}]
    log, ans, steps = [], "", 0
    for steps in range(1, 15):
        progress(f"step {steps}/14: thinking")
        m = _chat(model, msgs, CODE_TOOLS); msgs.append(m)
        calls = m.get("tool_calls")
        if not calls:
            ans = m.get("content", ""); break
        for c in calls:
            n, a = c["function"]["name"], c["function"]["arguments"]
            progress(f"step {steps}/14: {n} {str(list(a.values())[:1])[:50]}")
            msgs.append({"role": "tool", "tool_name": n, "content": _tool(ws, n, a, log)})
    else:
        msgs.append({"role": "user", "content": "Stop. Summarize what you built, what you verified by running it, and what is unverified."})
        ans = _chat(model, msgs).get("content", "")
    return {"answer": ans or "(no summary)", "sources": [], "files": _collect(ws),
            "log": "\n\n".join(log)[-4000:], "project": proj, "steps": steps}

HEALTH_SYS = ("You help a person understand their own health information. You are not a doctor: do not diagnose, prescribe, or give "
  "medication doses. Explain terms and numbers plainly, say what the data does and does not show, state uncertainty, and suggest "
  "questions to ask a clinician. Use only the material provided and the question; if something is not in it, say so. For red-flag "
  "symptoms (chest pain, trouble breathing, stroke signs, severe bleeding, thoughts of self-harm) tell them to seek urgent care now. Be concise.")

def _read_health_file(name):
    base = os.path.basename(name); p = os.path.join(HEALTH, "uploads", base)
    ext = base.lower().rsplit(".", 1)[-1]
    if ext in ("csv", "xlsx"):
        import pandas as pd
        df = pd.read_csv(p) if ext == "csv" else pd.read_excel(p)
        txt = (f"Table: {len(df)} rows, columns {list(df.columns)}\nFirst rows:\n{df.head(20).to_string()}\n"
               f"Summary statistics:\n{df.describe(include='all').to_string()}")
    elif ext == "pdf":
        from pypdf import PdfReader
        txt = "\n".join((pg.extract_text() or "") for pg in PdfReader(p).pages)
        if not txt.strip(): txt = "(no text found; this PDF may be a scan, which would need OCR)"
    else:
        txt = open(p, errors="replace").read()
    return txt[:8000]

def health(payload, progress):
    model = payload.get("model") or "qwen2.5:7b-instruct"
    parts, used = [], []
    for n in (payload.get("files") or [])[:5]:
        progress("reading " + os.path.basename(n)[:30])
        try:
            parts.append(f"=== FILE: {os.path.basename(n)} ===\n" + _read_health_file(n)); used.append(os.path.basename(n))
        except Exception as e:
            parts.append(f"=== FILE: {n} ===\n(could not read: {e})")
    material = "\n\n".join(parts)[:12000]
    user = payload["question"] + (("\n\nMaterial provided:\n" + material) if material else "")
    progress("thinking")
    ans = _chat(model, [{"role": "system", "content": HEALTH_SYS}, {"role": "user", "content": user}]).get("content", "")
    return {"answer": ans + "\n\n**Note:** This is general information from a local AI, not medical advice. Check anything important with a doctor or pharmacist.",
            "sources": [], "files_used": used}
