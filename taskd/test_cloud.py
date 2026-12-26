"""Tests for cloud.py: which turns go to Claude, what is sent, and that any failure falls back to the local talker.
The API is faked (no key, no network, nothing billed); temporary files.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_cloud.py
"""
import os, sys, tempfile, threading
import anthropic, httpx2
import cloud, features, brain, converse, intent, did, intent_log

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

tmp = tempfile.mkdtemp()
cloud.FILE, cloud.KEY_FILE, features.FILE = (os.path.join(tmp, n) for n in ("cloud.json", "key", "features.json"))
os.environ.pop("ANTHROPIC_API_KEY", None)
brain.mems = lambda: ["Nora's house is in Ashford"]
did.log = intent_log.log = lambda *a, **k: None

class Final:
    def __init__(self, stop="end_turn"):
        self.stop_reason = stop; self.usage = type("U", (), {"input_tokens": 300, "output_tokens": 60})()
class Stream:
    def __init__(self, text, stop="end_turn"): self.text, self.stop = text, stop
    def __enter__(self): return self
    def __exit__(self, *a): return False
    @property
    def text_stream(self): return iter([self.text[i:i + 7] for i in range(0, len(self.text), 7)])
    def get_final_message(self): return Final(self.stop)
calls = []
class Fake:
    """Stands in for anthropic.Anthropic: records each request, answers ANSWER (or raises RAISE)."""
    ANSWER, STOP, RAISE = "Use a breathable chalk paint. Let the wall dry for two weeks first.", "end_turn", None
    def __init__(self):
        outer = self
        class M:
            def __init__(s, beta): s.beta = beta
            def stream(s, **kw):
                calls.append({"beta": s.beta, **kw})
                if outer.RAISE: raise outer.RAISE(s.beta)
                return Stream(outer.ANSWER, outer.STOP)
        self.messages = M(False); self.beta = type("B", (), {"messages": M(True)})()
fake = Fake()
cloud.client = lambda: fake
def api_error(cls, code):
    r = httpx2.Response(code, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    return cls("x", response=r, body=None)

scenario("ready or not")
check("no key: not ready, and says why", not cloud.ready() and "no key yet" in cloud.why_not())
check("so nothing goes to the cloud", not cloud.wants("how do I fix a damp wall before tiling"))
open(cloud.KEY_FILE, "w").write("test-key\n")
check("with a key: ready", cloud.ready() and cloud.why_not() == "")
features.set_on("cloud", False); check("switched off: not used", not cloud.wants("how do I fix a damp wall before tiling")); features.set_on("cloud", True)

scenario("which turns")
for t in ["how do I fix a damp wall before tiling", "What's the mix for a chalk paint?", "Just how to assemble the different pieces of wood.",
          "do you have any technique to advise me for carpentry", "why does my screed crack when it dries", "Ask Claude what a dovetail joint is",
          "is it better to use oak instead of pine for the stairs", "what does it mean when the pressure is falling",
          "can you explain how to mix chalk paint", "do you know how long tile adhesive takes to dry", "why do cats purr?", "Hey Karu, tell me about the moon"]:
    check(f"cloud: {t!r}", cloud.wants(t))
for t in ["Hey Karu, how are you?", "what's up Karu", "tell me a story about a little fox", "we just got back from a walk with the dog", "yeah perfect",
          "what's on the shopping list", "can you turn on the music", "where is Robin", "do you like winter?", "what's your favourite season?", "good night Karu", "ok",
          "can you say something", "Karu, can you open my last WhatsApp messages?", "What about you? What have you been doing today?", "I don't know, but can we just talk?",
          "Hey Karu, what time is it?", "how is the server", "Hey, Karu, can you...", "my album collection is huge, isn't it?"]:
    check(f"home:  {t!r}", not cloud.wants(t))

scenario("what is sent, and what comes back")
said = []
hist = [{"role": "assistant", "content": "Hello!"}, {"role": "user", "content": "I'm renovating a bathroom"}, {"role": "assistant", "content": "Nice. Which part?"}]
out = cloud.reply("how do I fix a damp wall before tiling", hist, said.append)
c = calls[-1]
check("the answer, a sentence at a time", out == Fake.ANSWER and said == ["Use a breathable chalk paint.", "Let the wall dry for two weeks first."], said)
check("Sonnet 5.5 by default, low effort, with the API's own fallback", c["model"] == "claude-sonnet-5-5" and c["output_config"] == {"effort": "low"} and c["beta"] and c["fallbacks"] == "default", {k: c[k] for k in c if k not in ("system", "messages")})
check("the conversation, user first, then the question", [m["role"] for m in c["messages"]] == ["user", "assistant", "user"] and c["messages"][-1]["content"] == "how do I fix a damp wall before tiling", c["messages"])
check("what he was asked to remember goes along", "Nora's house is in Ashford" in c["system"] and "spoken out loud" in c["system"])
check("counted for the month", cloud.get_cloud()["month"] == {"asks": 1, "in": 300, "out": 60}, cloud.get_cloud()["month"])
check("the follow-up goes there too", cloud.wants("and for oak"))
cloud._last["t"] = 0

scenario("the model in the settings")
check("three to choose from", [m["id"] for m in cloud.get_cloud()["models"]] == ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"])
cloud.post_cloud({"model": "claude-haiku-5-5"}); cloud.reply("what is a dovetail joint", [], None)
check("Haiku: asked without the fallback option", calls[-1]["model"] == "claude-haiku-5-5" and not calls[-1]["beta"] and "fallbacks" not in calls[-1], calls[-1].keys())
cloud.post_cloud({"model": "claude-sonnet-5-5"})
it = next(i for g in features.listing()["groups"] for i in g["items"] if i["id"] == "cloud")
check("shown in “What Karu can do” with its choice", it["choice"]["value"] == "claude-sonnet-5-5" and len(it["choice"]["options"]) == 3 and it["note"].startswith("This month: 2 questions"), it)

scenario("when it fails, the local talker answers")
converse.reply = lambda text, history=None, on_text=None, **k: (on_text and on_text("Local answer."), setattr(converse.why, "failed", ""), "Local answer.")[2]
intent._doer = lambda *a, **k: None
def turn(text):
    said = []
    say, _, _ = intent._split(text, [], (), said.append, None, None, 0.0)
    return say, said
check("a question: the cloud's words", turn("how do I fix a damp wall before tiling")[0] == Fake.ANSWER)
cloud._last["t"] = 0
check("small talk: the local talker's", turn("hey Karu, how are you today")[0] == "Local answer.")
for name, exc in [("the key refused", lambda b: api_error(anthropic.AuthenticationError, 401)), ("rate limited", lambda b: api_error(anthropic.RateLimitError, 429)),
                  ("a server error", lambda b: api_error(anthropic.APIStatusError, 529)),
                  ("no network", lambda b: anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")))]:
    fake.RAISE = exc
    check(f"{name}: local", turn("how do I fix a damp wall before tiling")[0] == "Local answer.")
fake.RAISE = None
fake.beta.messages.stream = lambda **kw: (_ for _ in ()).throw(api_error(anthropic.BadRequestError, 400))
check("the fallback option refused: asked once more without it", turn("how do I fix a damp wall before tiling")[0] == Fake.ANSWER and not calls[-1]["beta"], calls[-1].get("beta"))
fake = Fake(); cloud.client = lambda: fake
Fake.STOP = "refusal"
check("declined: local", turn("how do I fix a damp wall before tiling")[0] == "Local answer.")
Fake.STOP = "end_turn"
Fake.ANSWER = "Sure, playing some jazz for you now. Enjoy!"
say, said = turn("could you explain what would be good to hear")
check("a claim from the cloud is held like any other", "playing some jazz" not in say and intent.NOT_DONE in said, said)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
