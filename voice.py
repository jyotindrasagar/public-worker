"""Speech to text for the Worker Live panel. One JSON line in {path, lang}, one '@@' line out {text}."""
import sys, json, os, pathlib

root = pathlib.Path(sys.argv[1])
sys.path[:0] = [str(root), str(root / "transcribe")]
import engine  # noqa: E402

for line in sys.stdin:
    try:
        q = json.loads(line)
        r = engine.quick([q["path"]], "hi" if q.get("lang") == "hi" else "en")[0]
        for f in (r.get("txt"), r.get("srt")):  # only the words are wanted here
            if f and os.path.exists(str(f)):
                os.remove(str(f))
        out = {"text": " ".join(r["text"].split())}
    except Exception as e:  # noqa: BLE001
        out = {"error": str(e)}
    print("@@" + json.dumps(out), flush=True)
