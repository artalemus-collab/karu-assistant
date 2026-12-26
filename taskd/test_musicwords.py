"""What's said about music -> the command (musicwords.py). Nothing is played.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_musicwords.py
"""
import sys
import musicwords

failed = 0
def check(name, ok, detail=""):
    global failed; failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))


for text, want in [("hey karu, i love this song", {"cmd": "love"}), ("Karu, I love this song!", {"cmd": "love"}),
                   ("i don't like this song", {"cmd": "dislike"}), ("radio karu", {"cmd": "radio"}),
                   ("play something like this", {"cmd": "radio"}), ("play radio like oasis", {"cmd": "radio", "query": "oasis"}),
                   ("play my favourites", {"cmd": "favourites"}), ("karu, next song", {"cmd": "next"}),
                   ("i love pizza", None), ("i love you", None),
                   # said 25 Oct - 1 Nov and slow (up to 40 s) or misunderstood
                   ("can you switch off the music", {"cmd": "pause"}), ("can you turn off the music", {"cmd": "pause"}),
                   ("just turn off the current music.", {"cmd": "pause"}),
                   ("can you turn on the music", {"cmd": "playany"}), ("can you tur on the music", {"cmd": "playany"}),
                   ("turn on the music", {"cmd": "playany"}), ("can you put the next song", {"cmd": "next"}),
                   ("can you put the next one", {"cmd": "next"}), ("Can you put next song?", {"cmd": "next"}),
                   ("the next song please", {"cmd": "next"}), ("can you switch to the next song?", {"cmd": "next"}),
                   ("can you switch the song", {"cmd": "next"}), ("can you put other music", None),
                   ("turn off the lights", None), ("can you put me down here", None)]:
    check(f"{text!r} -> {want}", musicwords.parse(text) == want, musicwords.parse(text))

print("FAILED: %d" % failed if failed else "all passed"); sys.exit(1 if failed else 0)
