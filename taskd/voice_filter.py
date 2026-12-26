"""Pure logic for /voice/transcribe's two guards against Whisper hallucinations: a silence/loudness check run
BEFORE sending audio to Whisper at all, and a blocklist check run on the transcript it returns. Split out from
api.py so it can be unit-tested without importing the whole FastAPI app (see test_voice_filters.py).

Both the blocklist and the thresholds live in ~/karu/data/voice_filters.json (persona.filters()) -- edit
that file, not this one, to tune them.
"""
import re
import config
import persona


def pcm_stats(pcm):
    """(duration_ms, rms 0-1) for 16-bit mono PCM at 16 kHz -- the only two numbers ever logged about a
    rejected clip; the audio itself never is."""
    import array
    n = len(pcm) // 2
    duration_ms = n / 16000 * 1000
    if n == 0:
        return 0.0, 0.0
    samples = array.array("h")
    samples.frombytes(pcm[:n * 2])
    rms = (sum(s * s for s in samples) / n) ** 0.5 / 32768
    return duration_ms, rms


def is_too_quiet(pcm, filt=None):
    """True if this clip is too short or too quiet to plausibly contain real speech -- reject it before ever
    calling Whisper. Returns (reject: bool, duration_ms, rms) so the caller can log the numbers either way."""
    filt = filt or persona.filters()
    duration_ms, rms = pcm_stats(pcm)
    reject = duration_ms < filt.get("min_ms", 350) or rms < filt.get("min_rms", 0.004)
    return reject, duration_ms, rms


def norm_for_blocklist(text):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", (text or "").lower())).strip(" '")


def is_hallucination(text, filt=None):
    """True if `text` matches a known Whisper hallucination (voice_filters.json) once normalized -- also catches
    a blocklisted phrase repeated back to back two or more times ("thank you thank you thank you"), another
    common hallucination pattern on near-silent audio. An empty/whitespace-only transcript also counts (nothing
    was actually said)."""
    filt = filt or persona.filters()
    n = norm_for_blocklist(text)
    if not n:
        return True
    hallus = [norm_for_blocklist(h) for h in (filt.get("hallucinations") or []) if norm_for_blocklist(h)]
    if n in set(hallus):
        return True
    words = n.split()
    for h in hallus:
        hwords = h.split()
        length = len(hwords)
        if length and len(words) >= 2 * length and len(words) % length == 0:
            chunks = [words[i:i + length] for i in range(0, len(words), length)]
            if all(c == hwords for c in chunks):
                return True
    # Whisper's --initial-prompt (the wyoming-whisper container's hint words) echoed back as the transcript:
    # "Play, pause, next, volume, lyrics." was logged as a user request on 2026-10-28. Three or more words that ALL
    # come from the hint list is that echo -- a real request always has other words ("play the next song").
    hint = set(norm_for_blocklist(" ".join(filt.get("prompt_words") or PROMPT_WORDS)).split())
    if len(words) >= 3 and all(w in hint for w in words):
        return True
    return False


PROMPT_WORDS = ["Karu", config.PARTNER, config.OWNER, "Navidrome", *([config.PLACE] if config.PLACE else []), "Play", "pause", "next", "volume", "lyrics"]   # = the container's --initial-prompt
