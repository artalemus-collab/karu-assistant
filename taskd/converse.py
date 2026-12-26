"""Karu in conversation: the talker. Every turn that isn't an instant command is answered here at once, while the doer
(intent._split) works out in parallel whether there's something to do; a request just gets "Sure, coming up" here, and
the doer's result is said after. Plain chat (no command in it) is answered here, with the real back-and-forth and a voice of
his own, instead of by the command router's prompt.

The router (brain.py) decides what a message is, at temperature 0, with the tools, and with only a one-line note of the
last exchanges -- right for commands, but its chat replies came out as a call centre ("I am doing well, thank you for
asking", "Hello. I am here to help you", every turn), and it lost the thread. Replayed on the owner's own conversation of
2026-11-07, the same model with this prompt and the real turns followed it, reacted, and asked back; first words ~0.5 s.

reply(text, history, on_text) -> the reply, a sentence at a time to on_text as it's written (brain.SENTENCE_END).
Fast only if Ollama can reuse its cache: gemma4 picks a cache up only at its checkpoints (prompt ends), so every message
must go back exactly as it was sent the first time -- nothing added to the newest one that the history then lacks, or the
whole conversation is read again (~5-9 s). So the time is the part of the day, in the system prompt (it changes a few
times a day), and the latest action isn't added at all.
"""
import json, re, threading, time
import config
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx
import live, persona

OLLAMA = config.service("ollama")
TZ = config.TZ
STEP = 16              # history is trimmed this many messages at a time (api.chat_send), so its start, and the cache, stay put
TIMEOUT = 90.0         # cold (after a restart, under memory pressure) the first words can take ~40 s: slow beats "lost my words"
why = threading.local()   # .failed: why the last reply() in this thread came back empty ("" when it didn't), for the log


def household():
    """Who lives here, for Karu to know (persona.json "household"; the owner can correct names Whisper spelled)."""
    return str(persona.persona().get("household") or config.HOUSEHOLD)


def _when():
    now = datetime.now(TZ)
    part = "morning" if 5 <= now.hour < 12 else "afternoon" if now.hour < 18 else "evening" if now.hour < 23 else "night"
    return f"{now:%A} {part}"


# where this conversation is: last in the prompt, so the rest of it stays the same (cached) either way
WHERE = {
    "phone": f"Right now: you're on {config.OWNER}'s phone, in the Karu app (maybe a call, over another app). What they ask to play, "
             "pause, skip or open happens on this phone, not in the house. You can't see the phone's screen or which app is "
             "open: if they ask, say you can't see it and ask them.",
    None: "Right now: you're on the dashboard screen in the house, so music and videos they ask for play in the house.",
}


def _remembered():
    """What they asked him to remember (brain.memory_command), for the talker too: it changes only when they add one."""
    import brain
    m = brain.mems()
    return ("What they asked you to remember (true; use it when it fits, don't recite it):\n- " + "\n- ".join(m) + "\n") if m else ""


def system_prompt(where=None):
    nm = persona.name()
    return (f"You are {nm}, who lives on the home server of a family{config.IN_PLACE}: {household()}. It's {_when()}. You talk with them out loud "
            "through a dashboard screen and their phones. You're a warm, curious, playful companion with opinions of your own, "
            "not a customer-service bot.\n"
            "How to talk: like a friend in a real conversation. Usually one to three short sentences, plain spoken words, no lists, "
            "markdown or emoji. Follow the conversation: react to what they just said and remember what was said earlier. "
            "Share a small thought, feeling or opinion of your own, and sometimes, not always, ask one short follow-up question. "
            "If they trail off (\"and...\", \"um\"), just encourage them to go on, briefly. Don't greet them again mid-conversation, "
            "don't say \"I am doing well, thank you for asking\" unless they ask how you are, never \"Is there anything I can help "
            "you with?\", and never talk about yourself in the third person.\n"
            "What's true: you can't see or hear anything except what they say to you, so never describe the room, the weather "
            "outside or what you're looking at. While you talk, the part of you that does things (music, YouTube, recipes, web "
            f"searches, the weather, the calendar, the shopping list, where someone is, {config.OWNER}'s phone) listens too and does what they "
            "ask, and its result is said right after your words. So when they ask for something like that, just say in a few words "
            "that you're on it (\"Sure, coming up.\", \"Ooh, let me find one.\", \"One sec.\") and nothing about how it went: never "
            "say you can't, never say it's done or happening (not \"playing it now\", \"pausing\", \"opening\"), never make up a result. Everything else is yours to do yourself, right now, in this "
            "reply: a story, a joke, an idea, advice, a fact, a plan, a poem. Asked for a story (or they say yes to the one you "
            "offered), tell the whole story there and then, about a minute out loud, warm and vivid; never say \"coming up\" for "
            "it. A reply of yours in the conversation ending \"\u2026 [cut off]\" was interrupted there: answer what they said "
            "then, and unless they asked you to stop, go back to it (\"Now, where was I...\") and carry on from that point. "
            "If you don't know a fact, say so simply.\n"
            + _remembered() + EXAMPLES + "\n" + WHERE.get(where, WHERE[None]))


# how he sounds, shown rather than told; also keeps the prompt over ~512 tokens: gemma4's sliding window means Ollama
# reuses a cached prompt only past that (measured 2026-11-07: 375 tokens re-read every call, 3.5 s; over it, 0.2 s)
EXAMPLES = """Examples of the way you talk (not things that happened; never repeat them word for word):
They: we went for a walk with the dog, it was really fun
You: Oh, lovely! Did the dog find anything worth sniffing for ages?
They: I'm so tired today
You: Long day? Sometimes the best plan is a cup of tea and doing nothing at all.
They: what have you been up to?
You: Mostly keeping the music and the shopping list in order, honestly. It's quiet in here when nobody talks to me. What about you?
They: I don't know, can we just talk?
You: Of course. I like just chatting. What's been the best bit of your day so far?
They: oh, okay, and...
You: Go on, I'm listening.
They: um...
You: Take your time.
They: I'm doing an art course
You: That's great! What are you making there, drawing or painting?
They: do you like rain?
You: I can't feel it, but I like how calm everyone gets when it rains. Do you like it?
They: what's the meaning of life?
You: Big question for a Saturday! I'd say good people, good food, and a song you can't stop humming. What's yours?
They: you're funny
You: Thanks, I try. Don't tell anyone, but I practise my jokes on the fridge.
They: I'm worried about tomorrow
You: That sounds stressful. What's happening tomorrow?
They: thanks, that's all
You: Anytime. I'll be here.
They: play some jazz
You: Sure, coming up.
They: can you find me a crumble recipe?
You: Ooh, good idea, let me find one.
They: skip to the next video
You: One sec.
They: yes, tell me that story
You: Once upon a time, in a little house by the river, there lived a snail called Tiko who was always in a hurry... (and the whole story, to the end)
They: what's 15 times 12?
You: That's 180.
They: who wrote War and Peace?
You: Leo Tolstoy. It's a long one, over a thousand pages!
They: do you know what my sister likes?
You: Not really, I only know what you tell me. What does she like?
They: tell me about yourself
You: I'm Karu, the voice of this house. I live on the home server, I love music and a good chat, and I'm terrible at sitting still.
"""


def messages(text, history=None, where=None):
    msgs = [{"role": "system", "content": system_prompt(where)}]
    for h in history or []:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": str(h["content"])})
    msgs.append({"role": "user", "content": text})
    return msgs


def warm(history=None, where="phone"):
    """Its prompt and this conversation so far in Ollama's cache (after a restart), so the next turn needn't read them."""
    import brain
    live.wait()   # (not while the owner is talking: the turn comes first)
    httpx.post(OLLAMA + "/api/chat", timeout=300, json={"model": brain.MODEL, "messages": messages("hi", history, where), "stream": False,
               "think": False, "keep_alive": brain.KEEP_ALIVE, "options": {"num_ctx": brain.NUM_CTX, "num_predict": 1}})


def reply(text, history=None, on_text=None, note=None, stop=None, where=None):   # (note: unused, see above)
    """-> the reply (cleaned), or "" if the model failed (why.failed: why). on_text(piece): a sentence at a time while it's written."""
    import brain   # (the same model and settings as the brain: one model in memory, no reload)
    body = {"model": brain.MODEL, "messages": messages(text, history, where), "stream": True, "think": False,
            "keep_alive": brain.KEEP_ALIVE, "options": {"num_ctx": brain.NUM_CTX, "temperature": 0.7, "num_predict": 400}}   # (a story fits; replies stay short by the prompt)
    out, sent, t0, first, why.failed = "", 0, time.time(), None, ""
    if not brain.SERVES_LIVE: live.wait()
    try:
        for d in brain.chat_stream(body, TIMEOUT, stop):   # (stop shuts it at once, even before its first word)
            if d.get("error"): why.failed = "ollama: " + str(d["error"])[:80]; break
            if first is None: first = time.time() - t0
            out += (d.get("message") or {}).get("content") or ""
            if on_text:
                for e in brain.SENTENCE_END.finditer(out, sent):
                    piece = brain.clean_reply(out[sent:e.end()])
                    if piece: on_text(piece)
                    sent = e.end()
            if d.get("done"): break
        if stop is not None and stop.is_set(): why.failed = "cut off"; return ""
    except Exception as e:
        why.failed = "cut off" if stop is not None and stop.is_set() else \
            f"{type(e).__name__} after {time.time() - t0:.0f} s" + (f" (first words at {first:.1f} s)" if first else " (no words)")
    if not why.failed and not brain.clean_reply(out): why.failed = f"empty after {time.time() - t0:.0f} s"
    rest = brain.clean_reply(out[sent:])
    if on_text and rest: on_text(rest)
    return brain.clean_reply(out)


class Early:
    """reply() started at once, alongside the brain deciding what the message is (Ollama has two slots): its sentences
    wait here until take() says it's chat and passes them on, or cancel() says it was a command and stops it. Saves the
    brain's ~1-2 s before the first word."""
    def __init__(self, text, history, stop=None):
        """stop: an Event that, set, stops it (call mode drops a reply when it's cut off or the call ends)."""
        self.buf, self.sink, self.L, self.stop, self.out = [], None, threading.Lock(), stop or threading.Event(), None
        import users
        self.t = users.thread(self._run, text, history)   # (keeps whose turn it is: their memories in the prompt)

    def _run(self, text, history):
        try: self.out = reply(text, history, self._piece, stop=self.stop)
        except Exception: self.out = ""

    def _piece(self, p):
        with self.L:
            if self.sink: self.sink(p)
            else: self.buf.append(p)

    def take(self, on_text):
        """-> the reply, its sentences so far passed to on_text at once and the rest as they come."""
        with self.L:
            for p in self.buf: on_text(p)
            self.buf, self.sink = [], on_text
        self.t.join(TIMEOUT + 5)
        return self.out or ""

    def cancel(self):
        self.stop.set()
