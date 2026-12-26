"""Tests for voice_filter.py: the known-hallucination blocklist and the silence/loudness rejection used by
/voice/transcribe, both driven by ~/karu/data/voice_filters.json (persona.filters()).

    cd ~/karu/taskd && ~/karu/venv/bin/python test_voice_filters.py
"""
import sys, math, struct
import voice_filter as vf

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

FILT = {
    "hallucinations": ["thanks for watching", "thank you for watching", "thank you", "subscribe",
                        "like and subscribe", "please subscribe", "you", "bye", "the end"],
    "min_ms": 350,
    "min_rms": 0.004,
}

def tone_pcm(duration_s, amplitude, rate=16000, freq=220):
    """A pure sine tone at 16-bit PCM, `amplitude` in 0-1 of full scale -- a stand-in for "real speech energy"
    without needing an actual voice sample (RMS of a sine at amplitude A is A/sqrt(2), used below)."""
    n = int(duration_s * rate)
    return b"".join(struct.pack("<h", int(amplitude * 32767 * math.sin(2 * math.pi * freq * i / rate))) for i in range(n))

def silence_pcm(duration_s, rate=16000):
    return b"\x00\x00" * int(duration_s * rate)

# ---------------- hallucination blocklist ----------------
scenario("is_hallucination(): known Whisper hallucinations are caught, case/punctuation-insensitively")
for text in ["Thanks for watching!", "thank you.", "Subscribe", "Like and subscribe.", "please SUBSCRIBE",
             "You", "Bye.", "The end", "  thank you  "]:
    check(f"{text!r} is a known hallucination", vf.is_hallucination(text, FILT), text)

scenario("is_hallucination(): a blocklisted phrase repeated (a common hallucination-loop pattern) is also caught")
check("'thank you thank you thank you thank you' is caught", vf.is_hallucination("thank you thank you thank you thank you", FILT))
check("'bye bye bye bye bye' is caught", vf.is_hallucination("bye bye bye bye bye", FILT))

scenario("is_hallucination(): an empty or whitespace-only transcript counts as one too")
for text in ["", "   ", None]:
    check(f"{text!r} counts as a hallucination (nothing was said)", vf.is_hallucination(text, FILT))

scenario("is_hallucination(): real commands and conversation are never dropped")
for text in ["play some jazz", "Hey Karu, what's the weather in Baku?", "turn up the volume",
             "thank you for helping me find my keys", "set the timer for ten minutes"]:
    check(f"{text!r} is NOT a hallucination", not vf.is_hallucination(text, FILT), text)
# the one deliberately tricky case: "thank you for helping..." contains the blocklisted *phrase* "thank you" as a
# substring, but isn't an exact (normalized) match to the blocklist entry -- it must not be dropped.

# ---------------- silence/loudness rejection ----------------
scenario("is_too_quiet(): a real-speech-level tone, long enough, is accepted")
pcm = tone_pcm(2.0, amplitude=0.2)   # rms ~= 0.2/sqrt(2) =~ 0.141, well above min_rms
reject, dur, rms = vf.is_too_quiet(pcm, FILT)
check(f"a 2s tone at amplitude 0.2 (rms={rms:.4f}) is accepted", not reject, (dur, rms))

scenario("is_too_quiet(): true silence is rejected regardless of length")
pcm = silence_pcm(2.0)
reject, dur, rms = vf.is_too_quiet(pcm, FILT)
check(f"2s of silence (rms={rms:.4f}) is rejected", reject, (dur, rms))

scenario("is_too_quiet(): a clip shorter than min_ms is rejected even if loud")
pcm = tone_pcm(0.1, amplitude=0.5)   # only 100ms, min_ms is 350
reject, dur, rms = vf.is_too_quiet(pcm, FILT)
check(f"a loud 100ms clip (duration_ms={dur:.0f}) is rejected for being too short", reject, (dur, rms))

scenario("is_too_quiet(): a quiet clip (below min_rms) is rejected even if long enough")
pcm = tone_pcm(2.0, amplitude=0.002)   # rms ~= 0.0014, below min_rms 0.004
reject, dur, rms = vf.is_too_quiet(pcm, FILT)
check(f"a 2s very-quiet clip (rms={rms:.4f}) is rejected for being too quiet", reject, (dur, rms))

scenario("is_too_quiet(): right at the edge of both thresholds")
pcm = tone_pcm(0.4, amplitude=0.2)   # 400ms (above min_ms=350), clearly loud enough
reject, dur, rms = vf.is_too_quiet(pcm, FILT)
check(f"a 400ms clip just over min_ms (duration_ms={dur:.0f}) is accepted", not reject, (dur, rms))

scenario("is_too_quiet(): empty audio is rejected without dividing by zero")
reject, dur, rms = vf.is_too_quiet(b"", FILT)
check("empty PCM is rejected cleanly", reject and dur == 0 and rms == 0, (dur, rms))

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
