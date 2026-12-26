"""Fast pre-check used by intent.decide() right before it would otherwise call the router LLM:
is this message confidently plain chat or noise, so that call can be skipped? Centroids were
built from a 125-item labeled set (91 real logged utterances + 34 hand-written) comparing this
approach against TEV1 (Ollama /v1/systemone) and Laya -- see
~/karu/workspaces/tev1-eval/REPORT.md. This embedding-centroid approach won on accuracy,
latency and RAM, with no new license question, so it's the only one wired in here.

Only ever used to SKIP the LLM call for confident "chat"/"noise" predictions -- never to pick a
music/weather/home_automation/other_command action itself (those keep going through the existing
regex/LLM pipeline exactly as before). A low-confidence or wrong call here just means business as
usual: decide() falls through to llm_parse() like it always did. Any failure (Ollama down, model
not pulled, bad response) returns (None, 0.0) so callers degrade to today's behavior with zero
risk of blocking a real command.
"""
import json, os
import config
import httpx

CENTROIDS_PATH = config.data("intent_classifier_centroids.json")
EMBED_MODEL = "nomic-embed-text"
OLLAMA = config.service("ollama")
EMBED_TIMEOUT = 2.0  # this only ever runs on the path that was about to wait 2-20s for the LLM anyway

_centroids = None  # {category: [float, ...]} unit vectors, lazy-loaded once


def _load_centroids():
    global _centroids
    if _centroids is None:
        with open(CENTROIDS_PATH) as f:
            _centroids = json.load(f)["centroids"]
    return _centroids


def _unit(v):
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v] if n > 0 else v


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def classify(text):
    """-> (category, margin) for the best match, or (None, 0.0) on any failure. margin is the
    gap between the best and second-best cosine similarity -- how much more confident the top
    category is than the runner-up, not a probability."""
    try:
        centroids = _load_centroids()
        r = httpx.post(f"{OLLAMA}/api/embed", json={"model": EMBED_MODEL, "input": text}, timeout=EMBED_TIMEOUT)
        vec = _unit(r.json()["embeddings"][0])
        sims = sorted(((cat, _dot(vec, cv)) for cat, cv in centroids.items()), key=lambda kv: kv[1], reverse=True)
        best_cat, best_sim = sims[0]
        margin = best_sim - (sims[1][1] if len(sims) > 1 else 0.0)
        return best_cat, margin
    except Exception:
        return None, 0.0


# Below this margin on the full eval set, a chat/noise call was wrong often enough (confused with
# a genuine other_command) that it's not worth skipping the LLM -- see REPORT.md's margin table.
SKIP_LLM_MARGIN = 0.08


def should_skip_llm(text):
    """True if this message is confidently chat/noise (nothing for the assistant to do) and the
    router LLM call can be skipped entirely."""
    cat, margin = classify(text)
    return cat in ("chat", "noise") and margin >= SKIP_LLM_MARGIN
