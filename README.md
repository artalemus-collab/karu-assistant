<h1 align="center">Karu</h1>

<p align="center"><b>A house assistant with a face.</b><br>It listens, talks, remembers the milk, and dances when the music is good.</p>

<p align="center"><img src="docs/pictures/dashboard.jpg" alt="The dashboard at dusk: Karu dancing, today's plans, who is home and the song playing" width="900"></p>

Karu lives on a small computer at home, with no graphics card. The dashboard shows the real sky outside, your little street
with whoever is home, and Karu himself, a bear who listens, thinks, naps and moves to the beat of what's playing.

## What it does

- **Say "Hey Karu"**, to the dashboard or the phone, and have a real back-and-forth.
- **It keeps the house going:** shopping list, calendar, reminders, weather, who is home.
- **It cooks with you.** It finds a well-rated recipe and reads it step by step.
- **It's yours to teach.** Automations are small Python files: save one and it's live two seconds later. [The guide](taskd/automations/README.md) is written for people who don't know much Python.
- **It comes along.** The Android app has the same voice, your photos (Immich), your files and a driving mode. The family's Telegram group can add to the lists.
- **It stays home.** The models run on your machine.

<p align="center"><img src="docs/pictures/calendar.jpg" alt="The calendar on the dashboard, in the morning" width="900"></p>

## The Android app

<p align="center"><img src="docs/pictures/android.png" alt="The Android app: Karu under today's sky, the shopping list and the guide" width="760"></p>

"Hey Karu" with the phone anywhere in the room, your lists and calendar, a widget, and a driving mode that reads to you. The wake
word is heard on the phone itself. [Get it on your phone](docs/ANDROID.md).

## What leaves the house

Web searches, the weather, and Telegram if you use it. Two more things are off until you switch them on: hard questions to
Claude, with your own Anthropic key, and a weekly self-improvement run, where Claude Code reads a trimmed report of what Karu
was asked and proposes small changes that you approve or reject. [`selfimprove.py`](taskd/selfimprove.py) says exactly what it sends.

## Start

You need Linux, Python 3.11 or newer, [Ollama](https://ollama.com), and about 16 GB of memory.

```bash
git clone https://github.com/artalemus-collab/karu-assistant.git
cd karu-assistant
./install.sh
```

Put your names, time zone and town in `config.json`, then:

```bash
cd taskd && ../venv/bin/uvicorn api:app --host 127.0.0.1 --port 8700 --no-proxy-headers
```

Open <http://127.0.0.1:8700/dash> and paste the key from `data/token`.

[docs/INSTALL.md](docs/INSTALL.md) adds the voice, Home Assistant, Telegram and the rest, one at a time, and
[docs/ANDROID.md](docs/ANDROID.md) builds the phone app.

## The Karu family

Three projects. Each works alone, and they get on well together.

- **Karu**, this one.
- [**Karu Music**](https://github.com/artalemus-collab/karu-music): your own songs, in an app you'll like using.
- [**Karu-tube**](https://github.com/artalemus-collab/karu-tube): YouTube where you say what you want more and less of.

Clone either of them next to this folder and restart Karu. They then run inside it, with the same address and the same key:
"play some jazz" works, the dashboard shows what's playing, and both open in a window there.

## What to expect

It was made for one home and shaped by it. It knows two people and a dashboard, and speaks English best, with some French. It
has run on Debian on one mini PC, so other setups will find things we haven't. The tests (`tests/run.sh`) use a made-up
family and touch nothing of yours.

## Thanks

[Ollama](https://ollama.com), [Home Assistant](https://www.home-assistant.io) with [Whisper and Piper](https://github.com/rhasspy),
[Immich](https://immich.app), [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) and [FastAPI](https://fastapi.tiangolo.com).
Weather by [Open-Meteo](https://open-meteo.com), CC BY 4.0. The people and plans in the pictures are made up.

## Licence

[GNU AGPL 3.0](LICENSE), the drawings included. Use it, change it, share it. If you run a changed version for other people, share your changes with them too.
