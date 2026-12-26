"""Live turns first: while the owner is talking to Karu, other prompts on Ollama wait, in any process.

Ollama has two slots, and a turn needs both (the talker and the doer, intent._split). Anything else on Ollama at the
same time -- a test run, the self-improve judge, learning from chats, the task worker's agents -- took a slot first, and
on this CPU the turn waited behind it: 40-60 s, then "Sorry, I lost my words there" (2026-11-07/08, each time during a
build or test run). So a turn marks Ollama as taken (a file in /dev/shm, seen by every process), and background work
calls wait() before each prompt.

    with live.turn(): ...        # intent.handle: a turn being answered
    live.wait()                  # background: returns once no turn is going (or after max_s)
"""
import os, threading, time
from contextlib import contextmanager

PATH = "/dev/shm/karu-live"   # holds "until when" (epoch seconds); tmpfs: no disk writes
HOLD_S = 60.0                 # a turn still marked after this is taken to be stuck (a crash): background goes on
AFTER_S = 4.0                 # after a turn, the next often follows (an answer to Karu's question): a little longer
_n, _lock = [0], threading.Lock()


def _mark(until):
    try:
        tmp = f"{PATH}.{os.getpid()}"
        with open(tmp, "w") as f: f.write(f"{until:.1f}")
        os.replace(tmp, PATH)
    except OSError:
        pass


def until():
    """-> until when Ollama is the live turn's (epoch seconds), 0 if no turn is going."""
    try:
        with open(PATH) as f: return float(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0.0


@contextmanager
def turn():
    with _lock:
        _n[0] += 1
        _mark(time.time() + HOLD_S)
    try:
        yield
    finally:
        with _lock:
            _n[0] -= 1
            _mark(time.time() + (HOLD_S if _n[0] else AFTER_S))


def wait(max_s=180.0):
    """Background work: waits while a live turn has Ollama. -> seconds waited."""
    t0 = time.time()
    while (left := until() - time.time()) > 0 and time.time() - t0 < max_s:
        time.sleep(min(0.5, left))
    return time.time() - t0
