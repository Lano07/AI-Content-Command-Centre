"""Synthesise narration sentences with Kokoro-82M (kokoro-onnx) on the CPU.

The command centre's worker runs this inside the isolated tools/kokoro environment;
everything else (timing, captions, joining the audio) happens in the worker, which
needs no machine-learning packages.

    python synthesize.py --model kokoro-v1.0.onnx --voices voices-v1.0.bin \
        --request request.json --out-dir out

request.json: {"voice": "af_heart", "lang": "en-us", "speed": 1.0,
               "chunks": ["First sentence.", "Second sentence."]}

Writes out/chunk_000.wav, ... (16-bit mono) and out/result.json:
    {"sample_rate": 24000,
     "chunks": [{"file": "chunk_000.wav", "samples": 1234, "phonemes": "..."}]}
Prints one JSON line per finished sentence, for progress: {"done": 1, "total": 2}
Exit code 2 means the request was wrong (for example an unknown voice).
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np
from kokoro_onnx import Kokoro


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--voices", required=True, type=Path)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()

    request = json.loads(args.request.read_text(encoding="utf-8"))
    chunks = [str(c) for c in request.get("chunks", []) if str(c).strip()]
    if not chunks:
        print("the request has no text", file=sys.stderr)
        return 2
    kokoro = Kokoro(str(args.model), str(args.voices))
    voice = str(request.get("voice", "af_heart"))
    if voice not in kokoro.get_voices():
        print(f"unknown voice '{voice}'", file=sys.stderr)
        return 2
    lang = str(request.get("lang", "en-us"))
    speed = float(request.get("speed", 1.0))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for index, text in enumerate(chunks):
        audio, rate = kokoro.create(text, voice=voice, speed=speed, lang=lang)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
        name = f"chunk_{index:03d}.wav"
        with wave.open(str(args.out_dir / name), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(pcm.tobytes())
        phonemes = kokoro.tokenizer.phonemize(text, lang)
        results.append({"file": name, "samples": int(pcm.size), "phonemes": phonemes})
        print(json.dumps({"done": index + 1, "total": len(chunks)}), flush=True)

    rate = 24000 if not results else int(rate)
    result = {"sample_rate": rate, "voice": voice, "lang": lang, "chunks": results}
    (args.out_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
