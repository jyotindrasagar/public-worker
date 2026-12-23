"""The private local door a Python app plugin (Blender, Cinema 4D, Houdini) opens for the connector.

    d = Door("blender", root, commands, hello)   commands: {name: (function, about, {arg: about}, [required])}
    d.open(); then call d.pump() on the app's main thread, many times a second

Requests come in on a thread and wait for pump(), because these apps may only be touched from their
main thread. 127.0.0.1 only, with a fresh random token per run, written to logs/studio/<app>.json.
"""

import ast
import contextlib
import hmac
import io
import json
import math
import os
import queue
import secrets
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def plain(v, depth=0):
    """Anything -> JSON: numbers, text, lists and dicts stay, app objects become their name."""
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return round(v, 5) if math.isfinite(v) else None
    if depth < 6:
        if isinstance(v, dict):
            return {str(k): plain(x, depth + 1) for k, x in v.items()}
        if isinstance(v, (list, tuple, set)):
            return [plain(x, depth + 1) for x in v]
    return str(v)


def run_code(code, scope):
    """Runs a script; the value of its last line comes back, plus anything printed."""
    tree, out, value = ast.parse(code), io.StringIO(), None
    last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    with contextlib.redirect_stdout(out):
        exec(compile(tree, "<claude>", "exec"), scope)
        if last is not None:
            value = eval(compile(ast.Expression(last.value), "<claude>", "eval"), scope)
    text = out.getvalue()[-8000:]
    return {"value": plain(value), "printed": text} if text else plain(value)


class Door:
    def __init__(self, app, root, commands, hello):
        self.app, self.commands, self.hello = app, commands, hello
        self.file = os.path.join(root, "logs", "studio", app + ".json")
        self.token, self.jobs, self.server = secrets.token_hex(24), queue.Queue(), None

    def open(self):
        door = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                size = int(self.headers.get("content-length") or 0)
                if self.headers.get("origin") or size > 2_000_000 or not hmac.compare_digest(str(self.headers.get("x-token") or "").encode(), door.token.encode()):
                    return self.reply(403, {"error": "no"})
                try:
                    m = json.loads(self.rfile.read(size))
                    job = {"cmd": str(m["cmd"]), "args": m.get("args") or {}, "done": threading.Event(), "out": None}
                except (ValueError, KeyError):
                    return self.reply(400, {"error": "bad request"})
                door.jobs.put(job)
                if not job["done"].wait(600):
                    job["dropped"] = True
                    job["out"] = {"error": "The app was busy for too long"}
                self.reply(200, job["out"])

            def reply(self, code, v):
                b = json.dumps(v).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True, name="claude-door").start()
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump({"app": self.app, "port": self.server.server_port, "token": self.token, "pid": os.getpid(),
                       "started": time.strftime("%Y-%m-%dT%H:%M:%S")}, f)
        return self

    def answer(self, cmd, args):
        if cmd == "hello":
            return {"app": self.app, **self.hello()}
        if cmd == "help":
            return [{"name": n, "about": c[1], "args": c[2], "need": c[3]} for n, c in self.commands.items()]
        if cmd not in self.commands:
            raise ValueError(f"Unknown command {cmd}. Known: {', '.join(self.commands)}")
        fn, _, known, need = self.commands[cmd]
        for k in need:
            if args.get(k) in (None, ""):
                raise ValueError("Missing " + k)
        return fn(**{k: v for k, v in args.items() if k in known})

    def pump(self):
        """Main thread: answer what is waiting. Never raises."""
        while True:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                return
            if job.get("dropped"):
                continue
            try:
                job["out"] = plain(self.answer(job["cmd"], job["args"]))
            except Exception as e:  # the caller sees it; the app carries on
                where = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == "<claude>"]
                job["out"] = {"error": f"{type(e).__name__}: {e}" + (f" (line {where[-1].lineno})" if where else "")}
            job["done"].set()

    def close(self):
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            self.server.server_close()
            self.server = None
        try:
            with open(self.file, encoding="utf-8") as f:
                mine = json.load(f).get("token") == self.token
            if mine:
                os.remove(self.file)
        except (OSError, ValueError):
            pass
