"""Call mode: one open line to Karu (a WebSocket, /call), like a phone call. The microphone streams the whole time and
Karu's voice streams back; between turns the line is just quiet. No button per turn, no wake word.

The client (the phone app's CallSession, the dashboard's call.js) sends 16 kHz mono 16-bit PCM all the time, in binary
messages, and says when its voice detector hears a voice ({"type": "vad", "on": true/false}) -- the phone's is Silero,
on audio its own echo cancellation has cleaned of Karu's voice. Here:

  - the words so far are worked out every PARTIAL_S while you talk (Whisper, not kept) and sent back as "partial",
    which also tells when you've finished: the quiet that ends a turn is longer when they end like "and", "um", "..."
    and shorter when they sound finished (phone.unfinished, as the app's Recorder);
  - a sentence that still comes out unfinished is held and joined with the next (twice at most);
  - the turn is answered as /phone/talk would (phone.answer for the phone's own commands, else chat_send: commands,
    or Karu in conversation, converse.py), its sentences and fillers spoken as they come: Piper's audio goes straight
    out in binary messages, the words as "say";
  - a voice while he's speaking that isn't his own echo (its words aren't mostly what he's saying) cuts him off at once;
  - "bye" (or GOODBYE_S of quiet) ends the call.

Client -> server: {"type": "start", "token", "client": "phone"|"dash", "conv", "lang", "media"}, then audio, "vad",
  {"type": "played"} when its speaker has played everything sent, {"type": "stop"} (a tap: stop talking), {"type": "end"},
  {"type": "say", "text"} (the phone's voice control has something to say: said like a notice), {"type": "busy"} (it's working).
Server -> client: {"type": "audio", "rate"} before voice audio, binary audio, {"type": "state", "state":
  listening|thinking|speaking}, "partial", "heard", "say", "flush" (drop the audio not yet played), {"type": "reply",
  "heard", "reply", "action", "buttons"} (what the app acts on, as /phone/talk's answer), {"type": "bye"}.
Nothing is recorded or kept but the words of each turn, in the chat, as with /phone/talk.
"""
import asyncio, json, logging, random, re, secrets, threading, time
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

public = APIRouter()
log = logging.getLogger("voice")

RATE = 16000
PARTIAL_S = 1.0          # the words so far, this often while you talk
PREROLL_MS = 400         # audio from before the voice detector noticed you, so the first word isn't clipped
END_MS, END_DONE_MS, END_MORE_MS = 1100, 700, 2500   # quiet that ends a turn (the client's detector is ~0.25 s late too)
MAX_TURN_S = 40
GOODBYE_S = 60           # nobody's said anything for this long: the call ends
BYE = re.compile(r"\b(?:bye|goodbye|good night|hang up|end (?:the )?call|that'?s all(?: for now)?|talk (?:to you )?later|"
                 r"by (?:karu|now|for now))\b[.!]*$", re.I)   # ("Okay, by Karu.": Whisper's spelling)


# the whole turn is a goodbye without the word (the owner: "That's it, Karu, thank you.", "No, thank you, that's
# fine.", "Yes, thank you. You can close it now."): he says goodbye and the call ends. A thank-you with something more
# after it ("Thank you. Can you put the music on?") isn't one
_CLOSE = (r"(?:that'?s (?:it|all|everything|fine|ok(?:ay)?|good|great|perfect|enough)(?: for (?:now|today|tonight))?|"
          r"(?:i'?m|we'?re) (?:good|done|fine|all set)(?: for (?:now|today))?|nothing else|no more|that'?ll be all|that will be all|all good|"
          r"you can (?:close|hang up|go)(?: (?:it|the (?:page|call|app)))?(?: now)?|(?:close|end) (?:it|the call|the page)(?: now)?|"
          r"(?:thanks|thank you|cheers)(?: (?:so|very) much| a lot| again| for (?:that|everything|your help|the help))?)")
_LEAD = r"(?:ok(?:ay)?|alright|all right|great|perfect|cool|no|yes|yeah|well|anyway|right|good|oh|nice)"
CLOSING = re.compile(rf"^(?:{_LEAD}[,.!]*\s+)*{_CLOSE}(?:[,.!]*\s+(?:{_CLOSE}|karu|{_LEAD}|then|now))*[,.!]*$", re.I)
GOODBYES = ("Anytime. Talk soon!", "You're welcome. Bye for now!", "My pleasure. Bye!", "Okay, talk later. Bye!")


def closing(text):
    t = re.sub(r"\s+", " ", str(text or "").strip().lower().replace("\u2019", "'"))
    return bool(t) and len(t.split()) <= 14 and bool(CLOSING.match(t))


def _words(t):
    return re.sub(r"[^a-z0-9' ]+", " ", str(t or "").lower()).replace("'", "").split()


def echo(heard, saying):
    """Is what the microphone heard mostly Karu's own words (his voice coming back), not someone talking over him?"""
    w, said = _words(heard), set(_words(saying))
    return bool(w) and sum(x in said for x in w) / len(w) >= 0.6


class Call:
    def __init__(self, ws, start):
        import api
        self.api, self.ws = api, ws
        self.token = str(start.get("token") or "")   # (checked in call_ws; it says whose turn each one is)
        import users
        self.who = users.who(self.token) or "home"
        self.client = start.get("client") if start.get("client") in ("phone", "dash") else "phone"
        conv = "" if self.client == "phone" else str(start.get("conv") or "")[:40]
        if conv and not api.cdb().execute("select 1 from convs where id=? and owner=?", (conv, self.who)).fetchone(): conv = ""   # (not theirs)
        self.conv = conv or api.phone_cid(self.who)   # (else their own "Phone" chat)
        self.lang = re.sub(r"[^a-z]", "", str(start.get("lang") or "en"))[:3] or "en"
        self.media = str(start.get("media") or "")[:80]
        self.out = asyncio.Queue()
        self.ring = bytearray()          # the last PREROLL_MS before a voice
        self.turn = bytearray()          # this turn's audio
        self.voice = False               # the client hears a voice now
        self.voice_ms = 0.0              # where in self.turn the voice was last heard
        self.quiet_at = None             # when the voice stopped (monotonic), while a turn is open
        self.words, self.words_len = "", 0   # the latest partial, of the first words_len bytes of the turn
        self.partial_task = None
        self.need_final = False          # the voice stopped: one more pass, over all of it (it ends the turn, and is its words)
        self.final_len = 0               # how much of the turn that pass heard
        self.held, self.holds = "", 0
        self.saying = ""                 # the reply he's speaking (for echo)
        self.speaking = False            # sent audio the client hasn't finished playing
        self.reply_task = None
        self.timeline = []               # this reply's pieces: (start s, length s, words), from when its voice began
        self.voice_t0 = None             # (monotonic) when this reply's first audio went out
        self.turn_t0 = 0.0               # (wall clock) when this reply's turn began, to find it in the chat
        self.last_voice = time.monotonic()
        self.closed = False

    # ---------------- the line ----------------
    async def send(self, msg):
        await self.out.put(msg)

    async def sender(self):
        while not self.closed:
            m = await self.out.get()
            if m is None: break
            if isinstance(m, (bytes, bytearray)): await self.ws.send_bytes(bytes(m))
            else: await self.ws.send_text(json.dumps(m))

    async def state(self, s):
        await self.send({"type": "state", "state": s})

    async def receive(self):
        while True:
            m = await self.ws.receive()
            if m.get("type") == "websocket.disconnect": return
            if m.get("bytes"):
                self.audio(m["bytes"])
                continue
            try: d = json.loads(m.get("text") or "{}")
            except ValueError: continue
            t = d.get("type")
            if t == "vad": await self.vad(bool(d.get("on")))
            elif t == "played":   # its speaker is done: nothing more of him to come back through the microphone
                self.speaking = False
                if not self.reply_task or self.reply_task.done(): self.saying = ""
            elif t == "stop": await self.hush()
            elif t == "media": self.media = str(d.get("media") or "")[:80]
            elif t == "busy": self.last_voice = time.monotonic()   # the phone is doing what was asked (voice control): not a quiet line
            elif t == "say":   # the phone's own words (voice control's), in his voice, at the next pause
                self.last_voice = time.monotonic()
                if text := str(d.get("text") or "").strip()[:300]: asyncio.create_task(self.notice(text, []))
            elif t == "end": return

    # ---------------- listening ----------------
    def audio(self, b):
        if self.turn or self.voice:
            if len(self.turn) < MAX_TURN_S * RATE * 2: self.turn += b
        else:
            self.ring += b
            del self.ring[:max(0, len(self.ring) - PREROLL_MS * 32)]

    async def vad(self, on):
        self.voice = on
        if on:
            self.last_voice = time.monotonic()
            if not self.turn: self.turn, self.ring = bytearray(self.ring), bytearray()
            self.quiet_at, self.need_final = None, False
        elif self.turn:
            self.voice_ms = len(self.turn) / 32
            self.quiet_at, self.need_final, self.final_len = time.monotonic(), True, 0

    def heard_it_all(self):
        """The latest words cover all the voice (the detector says it stopped ~0.25 s after it did)."""
        return bool(self.words) and self.words_len / 32 >= self.voice_ms - 200

    def quiet_needed(self):
        import phone
        if not self.heard_it_all(): return END_MS
        if phone.unfinished(self.words): return END_MORE_MS
        return END_DONE_MS if re.search(r"[.!?]$", self.words.strip()) else END_MS

    async def ticker(self):
        """Partials while you talk, the end of your turn, and the end of a call nobody's talking on."""
        last_partial = 0.0
        while not self.closed:
            await asyncio.sleep(0.05)
            now = time.monotonic()
            idle = not self.partial_task or self.partial_task.done()
            if self.turn and idle and self.need_final:   # the voice stopped: hear all of it, once
                self.need_final, last_partial = False, now
                self.partial_task = asyncio.create_task(self.partial())
            elif self.turn and idle and self.voice and now - last_partial >= PARTIAL_S and len(self.turn) > RATE:   # (from 0.5 s)
                last_partial = now
                self.partial_task = asyncio.create_task(self.partial())
            if self.turn and self.quiet_at:
                quiet = (now - self.quiet_at) * 1000
                done = self.heard_it_all() and not self.need_final
                if (done and quiet >= self.quiet_needed()) or quiet >= END_MORE_MS + 2000:   # (Whisper too slow: on anyway)
                    pcm, self.turn, self.quiet_at = bytes(self.turn), bytearray(), None
                    words = self.words if done else None
                    self.words, self.words_len = "", 0
                    asyncio.create_task(self.end_of_turn(pcm, words))
            if not self.speaking and not self.turn and now - self.last_voice > GOODBYE_S and not (self.reply_task and not self.reply_task.done()):
                await self.send({"type": "bye", "why": "quiet"}); self.closed = True; await self.out.put(None)

    async def partial(self):
        try:
            pcm = bytes(self.turn[-20 * RATE * 2:])
            text = (await self.api.whisper(pcm, self.lang)).strip()
            if not self.turn: return   # (the turn ended meanwhile)
            self.words, self.words_len = text, len(pcm) if len(self.turn) <= 20 * RATE * 2 else 0
            if text:
                if self.speaking and echo(text, self.saying): return   # his own voice
                if self.speaking: await self.hush()   # someone's talking over him: he stops
                await self.send({"type": "partial", "text": (self.held + " " + text).strip()})
        except Exception:
            pass

    async def end_of_turn(self, pcm, words):
        text = words if words is not None else (await self.api.whisper(pcm, self.lang)).strip()   # (the last partial heard it all)
        if not text: return
        if (self.speaking or (self.reply_task and not self.reply_task.done())) and echo(text, self.saying): return
        import phone
        text = (self.held + " " + text).strip()
        if self.holds < 2 and phone.unfinished(text):   # not over yet: wait for the rest
            self.held, self.holds = text, self.holds + 1
            await self.send({"type": "partial", "text": text + " …"})
            return
        self.held, self.holds = "", 0
        text = await asyncio.to_thread(self.api.heard_fix, self.conv, text)   # (heard.py)
        if self.reply_task and not self.reply_task.done():
            await self.hush()
            if phone.stop_only(text): return   # "stop": he has
        await self.send({"type": "heard", "text": text})
        self.reply_task = asyncio.create_task(self.answer(text))

    # ---------------- answering ----------------
    async def hush(self):
        """He stops: the reply being worked out is dropped, and the client drops the voice it hasn't played yet. The chat
        keeps only what was heard of it, marked cut off, so the talker can pick it up again (a story, cut by "and some
        music, please", went on in the chat as if it had been told to the end)."""
        if self.timeline and self.voice_t0 is not None and (self.speaking or (self.reply_task and not self.reply_task.done())):
            heard = time.monotonic() - self.voice_t0
            said = " ".join(w for start, length, w in self.timeline if start < heard).strip()
            asyncio.create_task(self.keep_cut(said, self.turn_t0))
        self.timeline, self.voice_t0 = [], None
        if self.reply_task and not self.reply_task.done(): self.reply_task.cancel()
        self.speaking, self.saying = False, ""
        await self.send({"type": "flush"})
        await self.state("listening")

    async def keep_cut(self, said, since):
        """The reply in the chat becomes what was heard of it, ending "... [cut off]" (once the chat has it: up to 30 s)."""
        conv = self.conv
        for _ in range(60):
            if await asyncio.to_thread(self.api.mark_cut, conv, since, said): return
            await asyncio.sleep(0.5)

    async def answer(self, text):
        import phone, intent
        self.timeline, self.voice_t0, self.turn_t0 = [], None, time.time()
        await self.state("thinking")
        say_all, action, buttons = [], None, []
        speak_q = asyncio.Queue()
        speaker = asyncio.create_task(self.speak_from(speak_q))
        stop = threading.Event()   # (cut off: the conversation reply stops being written too, and Ollama with it)
        try:
            mine = None
            if closing(text):   # goodbye, without the model: said, kept in the chat, and the call ends after it
                mine = (random.choice(GOODBYES), None)
                conv = self.conv
                await asyncio.to_thread(self.api.keep_turn, conv, text, mine[0])
            elif self.client == "phone":
                import users
                users.SPEAKER.set(self.who); phone.OWNER.set(self.who)   # (whose drive, contacts, calendar)
                mine = await asyncio.to_thread(phone.answer, text, self.media)
                if mine: self.api.keep_phone_turn(text, mine[0], self.api.phone_conv(self.who)); self.api.did.log(text, mine[0], where="phone")
            if mine:
                say, action = mine
                buttons = self.api.clarify.buttons(say)
                say_all.append(say); await speak_q.put(say)
            else:
                conv = self.conv
                if conv == self.api.phone_cid(self.who): self.api.phone_conv(self.who)
                loop = asyncio.get_running_loop()
                late = lambda say, b: loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.notice(say, b)))
                resp = await asyncio.to_thread(self.api.chat_send, conv, {"text": text, "from": "phone" if self.client == "phone" else "",
                                                                         "media": self.media, "_stop": stop, "_late": late},
                                               self.token)   # (the token the call started with: whose turn it is)
                async for line in resp.body_iterator:
                    for ln in (line.decode() if isinstance(line, bytes) else line).splitlines():
                        if not ln.strip(): continue
                        d = json.loads(ln)
                        if d.get("filler"): await speak_q.put(d["filler"])
                        if d.get("t"): say_all.append(d["t"]); await speak_q.put(d["t"])
                        if d.get("buttons"): buttons = d["buttons"]
                        if d.get("action"): action = d["action"]   # (music asked on the phone: its player)
                        if d.get("err") and not say_all: say_all.append("Sorry, something went wrong."); await speak_q.put(say_all[-1])
            await speak_q.put(None)
            await speaker
            reply = "".join(say_all).strip()
            await self.send({"type": "reply", "heard": text, "reply": reply, "action": action, "buttons": buttons})
            if BYE.search(text.strip()) or closing(text):
                await self.send({"type": "bye", "why": "bye"})
        except asyncio.CancelledError:
            stop.set()
            speaker.cancel()
            raise
        finally:
            if not speaker.done(): speaker.cancel()
            await self.state("listening")

    async def notice(self, say, buttons):
        """Something Karu did that finished after its turn ("The recipe's on the screen"): said at the next pause."""
        for _ in range(600):
            if self.closed: return
            if not self.turn and not self.voice and not self.speaking and not (self.reply_task and not self.reply_task.done()): break
            await asyncio.sleep(0.1)
        q = asyncio.Queue()
        await q.put(say); await q.put(None)
        await self.speak_from(q)
        await self.send({"type": "reply", "heard": "", "reply": say, "action": None, "buttons": buttons or []})

    async def speak_from(self, q):
        """Says each piece as it comes: Piper's audio straight to the client."""
        while True:
            piece = await q.get()
            if piece is None: return
            piece = piece.strip()
            if not piece: continue
            self.saying = (self.saying + " " + piece).strip()
            await self.send({"type": "say", "text": piece})
            first, length = True, 0.0
            start = sum(l for _, l, _ in self.timeline)   # (the client plays the pieces back to back)
            async for rate, chunk in self.api.piper_stream(piece, self.lang):
                if first:
                    await self.send({"type": "audio", "rate": rate}); await self.state("speaking"); first = False
                    if self.voice_t0 is None: self.voice_t0 = time.monotonic()
                self.speaking = True
                length += len(chunk) / 2 / rate
                await self.send(chunk)
            self.timeline.append((start, length, piece))


@public.websocket("/call")
async def call_ws(ws: WebSocket):
    await ws.accept()
    try:
        start = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
    except Exception:
        await ws.close(code=1008); return
    import api
    import users
    if start.get("type") != "start" or not users.who(str(start.get("token") or "")):   # (any of Karu's users: the owner, the partner, Home)
        await ws.close(code=1008); return
    c = Call(ws, start)
    log.info(f"call: started ({c.client})")
    t0 = time.time()
    sender, ticker = asyncio.create_task(c.sender()), asyncio.create_task(c.ticker())
    await c.state("listening")
    try:
        await c.receive()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        c.closed = True
        if c.reply_task and not c.reply_task.done(): c.reply_task.cancel()
        await c.out.put(None)
        ticker.cancel()
        try: await asyncio.wait_for(sender, 2)
        except Exception: sender.cancel()
        try: await ws.close()
        except Exception: pass
        log.info(f"call: ended after {time.time() - t0:.0f}s")
