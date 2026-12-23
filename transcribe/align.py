"""WhisperX forced alignment (runs in transcribe/.venv-align, one process per job).

Input: JSON file {"audio": path, "segments": [{"start","end","text"}]} (text from the
best transcription model). Output (last stdout line): JSON list of words
[{"w","s","e","score"}] in seconds. Exiting the process frees every byte of GPU memory.
"""

import json
import sys
import warnings

warnings.filterwarnings("ignore")


def main() -> None:
    req = json.loads(open(sys.argv[1], encoding="utf-8").read())
    import torch
    import whisperx

    # GPU only: the user keeps the CPU for other work. No silent CPU fallback.
    if not torch.cuda.is_available():
        sys.exit("WhisperX needs the GPU build of PyTorch (CUDA not available); run transcribe/install.ps1")
    torch.set_num_threads(2)  # the little CPU work left (audio decode, bookkeeping) stays light
    device = "cuda"
    model, meta = whisperx.load_align_model(language_code=req.get("language", "en"), device=device)
    audio = whisperx.load_audio(req["audio"])
    res = whisperx.align(req["segments"], model, meta, audio, device, return_char_alignments=False)

    words = []
    for w in res.get("word_segments", []):
        words.append({"w": w.get("word", "").strip(), "s": w.get("start"), "e": w.get("end"),
                      "score": round(float(w["score"]), 3) if w.get("score") is not None else None})
    # Tokens the aligner can't place (e.g. "$1,000"): interpolate between neighbours, flag them.
    for i, w in enumerate(words):
        if w["s"] is None or w["e"] is None:
            prev_e = next((words[k]["e"] for k in range(i - 1, -1, -1) if words[k]["e"] is not None), 0.0)
            nxt_s = next((words[k]["s"] for k in range(i + 1, len(words)) if words[k]["s"] is not None), prev_e)
            w["s"], w["e"], w["interpolated"] = prev_e, max(prev_e, nxt_s), True
        w["s"], w["e"] = round(w["s"], 3), round(w["e"], 3)
    print(json.dumps(words))


if __name__ == "__main__":
    main()
