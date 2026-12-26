# The phone app

"Hey Karu", photos, files, lists and driving mode. Java, for Android 11 and newer. You need the Android SDK (platform 35)
and Java 17.

**1. Tell it where your server is**, in `android/local.properties`:

```properties
sdk.dir=/home/you/Android/Sdk
karu.url=https://your-server.example:10000
immich.url=https://your-server.example:2283
homeassistant.url=https://your-server.example
```

**2. Get the wake word.** "Hey Karu" is recognised on the phone by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx). Its
library and models are too big for this repository, so this downloads them (about 60 MB) into `~/android/sherpa`:

```bash
android/get-sherpa.sh
```

**3. Build:**

```bash
cd android
./gradlew :app:assembleRelease
```

The app can also understand speech without the server, with a Whisper model it downloads from yours. Put
`base.en-encoder.int8.onnx`, `base.en-decoder.int8.onnx` and `base.en-tokens.txt` (sherpa-onnx's `whisper-base.en`) in
`data/phone-speech/whisper-base/`.

## Without installing anything

GitHub can build it for you. Fork this project, open **Actions** and turn them on. Then **Android app**, **Run workflow**. When it's
done, open the run: `karu-apk` is under "Artifacts". It's signed with a throwaway key, so it's for trying. An update needs your own
key, below.

This one starts with no address in it: type yours in the app's settings, with the key from `data/token`.

## Your own signing key

Without one, the app is signed with this computer's debug key, which is fine for trying. Make a key once and keep a copy:
updates only install when signed with the same key.

```bash
mkdir -p ~/android
keytool -genkeypair -v -keystore ~/android/karu.keystore -alias karu -keyalg RSA -keysize 4096 -validity 10000
(umask 077; echo 'password=YOUR PASSWORD' > ~/android/keystore.properties)
```
