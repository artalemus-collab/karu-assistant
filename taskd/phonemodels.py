"""The speech model the Android app runs on the phone (LocalSpeech.java), served from here so it never leaves the house.
Put the files in data/phone-speech/whisper-base/ (docs/INSTALL.md says where to get them); without them the app just uses
the server's Whisper.
"""
import os
import config
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

router = APIRouter()
FILES = {"whisper-base": ("base.en-encoder.int8.onnx", "base.en-decoder.int8.onnx", "base.en-tokens.txt")}


@router.get("/phone/speech-test/model/{model}/{name}")
def model_file(model: str, name: str):
    p = config.data("phone-speech", model, name) if name in FILES.get(model, ()) else ""
    if not p or not os.path.exists(p): raise HTTPException(404, "no such model on the server")
    return FileResponse(p, media_type="application/octet-stream")
