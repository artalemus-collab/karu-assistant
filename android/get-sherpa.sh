#!/bin/bash
# Gets what the phone app needs to hear "Hey Karu" (sherpa-onnx, Apache 2.0) into ~/android/sherpa, where
# android/app/build.gradle looks for it. About 60 MB to download. Run it once.
set -euo pipefail
OUT="$HOME/android/sherpa"; TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
REL=https://github.com/k2-fsa/sherpa-onnx/releases/download
KWS=sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01

get() {  # address, file, how its sha256 starts
  curl -fsSL --retry 3 -o "$TMP/$2" "$1"
  case "$(sha256sum "$TMP/$2")" in "$3"*) ;; *) echo "$2 isn't the file this was made with: stopping."; exit 1;; esac
}
get "$REL/v2.0.1/sherpa-onnx-jvm-2.0.1.jar" jvm.jar 8320e2457b6e38dd
get "$REL/v2.0.1/sherpa-onnx-static-link-onnxruntime-2.0.1.aar" lib.aar 07e042d97f3a6bd5
get "$REL/asr-models/silero_vad.onnx" silero_vad.onnx 9e2449e1087496d8
get "$REL/kws-models/$KWS.tar.bz2" kws.tar.bz2 f170013b4716e41b

mkdir -p "$OUT/jniLibs/arm64-v8a" "$OUT/assets/kws" "$OUT/assets/vad"
cp "$TMP/jvm.jar" "$OUT/sherpa-onnx-jvm-2.0.1.jar"
unzip -qoj "$TMP/lib.aar" 'jni/arm64-v8a/*' -d "$OUT/jniLibs/arm64-v8a"
cp "$TMP/silero_vad.onnx" "$OUT/assets/vad/"
tar xjf "$TMP/kws.tar.bz2" -C "$TMP"
cp "$TMP/$KWS"/{encoder,decoder,joiner}-epoch-12-avg-2-chunk-16-left-64.int8.onnx "$TMP/$KWS/tokens.txt" "$OUT/assets/kws/"
echo "Ready in $OUT"
