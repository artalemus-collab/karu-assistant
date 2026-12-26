# Install Karu

Do the first part, then add only what you want.

## 1. Karu itself

```bash
git clone https://github.com/artalemus-collab/karu-assistant.git
cd karu-assistant
./install.sh
```

This makes three things, all inside the folder: the Python packages (`venv/`), your settings (`config.json`) and Karu's
key (`data/token`). The key opens everything, so treat it like a password.

Edit `config.json`:

| Setting | What it is |
|---|---|
| `owner`, `partner` | The two people Karu knows. `home_assistant` is that person's name there, if it differs. `also_heard_as` helps when speech recognition misspells a name. |
| `household` | Who lives here, in a few words, for conversation. |
| `dog` | A name, and it walks about on the dashboard. Leave it empty for none. |
| `timezone`, `place` | Like `Europe/Paris`, and your town with its latitude and longitude. |
| `server.url` | The address your phones open (see part 5). |
| `apps` | Other sites for the dashboard's menu. |

Everything else you can set, with its default, is at the top of [`taskd/config.py`](../taskd/config.py).

**Check:** start it and open <http://127.0.0.1:8700/dash>.

```bash
cd taskd && ../venv/bin/uvicorn api:app --host 127.0.0.1 --port 8700 --no-proxy-headers
```

## 2. Understanding

Karu thinks with [Ollama](https://ollama.com) and two small models. Research and coding tasks use bigger ones, chosen in the app.

```bash
ollama pull gemma4:e2b
ollama pull nomic-embed-text
```

**Check:** write "add milk to the shopping list" in the chat.

## 3. Hearing and speaking

```bash
docker compose -f deploy/docker-compose.yml up -d
```

Browsers only allow the microphone on `https` or on the same machine, so talking from another device needs part 5.

**Check:** open the dashboard, press start, and say "Hey Karu, what's the weather?"

## 4. The rest, if you use it

**Karu Music and Karu-tube:** clone them next to this folder and restart Karu. It finds them by itself. Karu Music needs its
`navidrome.json` in Karu's `data/` folder. If you ran them alone before, copy what is in their `data/` folder too, except `token`.

```bash
cd ..
git clone https://github.com/artalemus-collab/karu-music.git
git clone https://github.com/artalemus-collab/karu-tube.git
```

Each of these is one small file in `data/`, readable only by you. Without the file, that feature stays off.

| For | File | What goes in it |
|---|---|---|
| Home Assistant: who's home, sensors, notifications | `ha_token` | A long-lived access token from your Home Assistant profile |
| Telegram: the family group | `telegram.json` | `{"token": "..."}` from @BotFather, then send `/bind` in the group |
| Better web search | `brave_api_key` | A Brave Search API key |
| Hard questions to Claude | `anthropic_key` | Your Anthropic API key. Those questions leave your house, and Anthropic charges for them |
| Files: `deploy/filebrowser-compose.yml` | `filebrowser.json` | Its login |

**Recognising faces** is off until you add two model files to `taskd/models/`, from
[OpenCV Zoo](https://github.com/opencv/opencv_zoo): `face_detection_yunet_2023mar.onnx` and
`face_recognition_sface_2021dec.onnx`. Only numbers describing a face are kept, not the pictures. Ask the people you enrol first.

## 5. Keep it running, and reach it from other devices

```bash
./install.sh services
```

This writes three systemd services and starts them. Karu listens on this machine only. The simplest way to reach it from
your phone, with `https`, is [Tailscale](https://tailscale.com):

```bash
tailscale serve --bg --https=10000 http://127.0.0.1:8700
```

Put the address it prints in `config.json` as `server.url`, and restart with
`sudo systemctl restart taskd-api taskd-worker taskd-automations`.

**Never put port 8700 on the internet:** Karu's key opens your whole house. Friends can use Karu Music, and phones
Karu-tube, through paths made for it. Each of those two projects has a page about that.

## Update

```bash
git pull && ./install.sh && sudo systemctl restart taskd-api taskd-worker taskd-automations
```

**Back up** `data/` and `config.json`. Everything Karu knows is there.
