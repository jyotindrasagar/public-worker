"""Apps that bring their own MCP server (Cinema 4D, Unreal Engine), reached through the studio connector.

Linked straight to a chat, such a server costs thousands of tokens in every message, used or not (Cinema 4D: 14,000).
Here its tools are listed by studio_help and run by studio_do, so a chat only pays for what it opens.

Which apps: `native: {url: ...}` in config/plugins.yaml. A server that wants a key is read from where the app itself put it
(the MCP settings of Claude on this PC) or from the environment variable STUDIO_<APP>_MCP_TOKEN. It is never written or shown.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path

import httpx

from .config import MODULE_ROOT

HTTP = httpx.Client(trust_env=False)
SETTINGS = (Path.home() / ".claude.json", Path.home() / ".claude" / "app-servers-off.json")
LOOKS = MODULE_ROOT / "logs" / "studio" / "looks"
_open: dict = {}  # url -> {"session": ..., "tools": [...]}


def _headers(app: str, url: str) -> dict:
    token = os.environ.get(f"STUDIO_{app.upper()}_MCP_TOKEN")
    if token:
        return {"Authorization": f"Bearer {token}"}

    def find(d):
        if isinstance(d, dict):
            if str(d.get("url", "")).rstrip("/") == url:
                return d.get("headers") or {}
            for v in d.values():
                if (r := find(v)) is not None:
                    return r
        return None
    for f in SETTINGS:
        try:
            if (r := find(json.loads(f.read_text(encoding="utf-8-sig")))) is not None:
                return r
        except (OSError, ValueError):
            pass
    return {}


def _post(app: str, url: str, method: str, params: dict | None, timeout: float, note: bool = False):
    s = _open.setdefault(url, {})
    head = {**_headers(app, url), "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if s.get("session"):
        head["mcp-session-id"] = s["session"]
    body = {"jsonrpc": "2.0", "method": method, **({} if params is None else {"params": params}), **({} if note else {"id": time.time_ns() % 10**9})}
    try:
        r = HTTP.post(url, headers=head, json=body, timeout=httpx.Timeout(timeout, connect=2))
    except httpx.TimeoutException as e:
        if isinstance(e, httpx.ConnectTimeout):
            raise ValueError("closed") from None
        raise ValueError(f"{app} did not answer in time. It may still be working on it: look before trying again.") from None
    except httpx.HTTPError:
        raise ValueError("closed") from None
    if r.headers.get("mcp-session-id"):
        s["session"] = r.headers["mcp-session-id"]
    if note:
        return None
    if r.status_code in (401, 403):
        raise ValueError(f"{app}'s own MCP refused the key. Copy the connection again from the app's MCP settings.")
    if r.status_code >= 300:
        raise LookupError(r.status_code)  # most often a session from before the app was restarted
    text = r.text
    if "event-stream" in r.headers.get("content-type", ""):
        text = [x[5:] for x in text.splitlines() if x.startswith("data:")][-1]
    v = json.loads(text)
    if "error" in v:
        raise ValueError(str(v["error"].get("message", v["error"])))
    return v["result"]


def _ask(app: str, url: str, method: str, params: dict | None = None, timeout: float = 180):
    for again in (False, True):
        try:
            if not _open.get(url, {}).get("ready"):
                _open[url] = {}
                r = _post(app, url, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "claude-studio", "version": "1"}}, 10)
                _open[url]["about"] = r.get("instructions") or ""
                _post(app, url, "notifications/initialized", {}, 10, note=True)
                _open[url]["ready"] = True
            return _post(app, url, method, params, timeout)
        except LookupError as e:
            _open.pop(url, None)
            if again:
                raise ValueError(f"{app}'s own MCP answered with error {e}") from None
        except ValueError as e:
            if str(e) == "closed":
                _open.pop(url, None)
                raise ValueError(f"{app}'s own MCP is not running") from None
            raise


def tools(app: str, url: str) -> list[dict]:
    if "tools" not in _open.get(url, {}):
        out, cursor = [], None
        while True:
            r = _ask(app, url, "tools/list", {"cursor": cursor} if cursor else {}, 20)
            out += r["tools"]
            cursor = r.get("nextCursor")
            if not cursor:
                break
        _open[url]["tools"] = out
    return _open[url]["tools"]


def about(app: str, url: str) -> str:
    tools(app, url)
    return _open[url].get("about", "")


def brief(t: dict) -> str:
    p = t.get("inputSchema", {}).get("properties", {})
    need = t.get("inputSchema", {}).get("required", [])
    first = re.split(r"(?<=[.!?])\s|\n", (t.get("description") or "").strip(), maxsplit=1)[0]
    return f"{t['name']}({', '.join(k if k in need else k + '?' for k in p)}): {first[:110]}"


def reads(t: dict) -> bool:
    return bool((t.get("annotations") or {}).get("readOnlyHint"))


def call(app: str, url: str, name: str, args: dict | None = None, timeout: float = 180):
    r = _ask(app, url, "tools/call", {"name": name, "arguments": args or {}}, timeout)
    texts, pictures = [], []
    for c in r.get("content", []):
        if c.get("type") == "text":
            texts.append(c["text"])
        elif c.get("type") == "image":
            LOOKS.mkdir(parents=True, exist_ok=True)
            f = LOOKS / f"{app}-{int(time.time() * 1000)}-{len(pictures)}.{'jpg' if 'jp' in c.get('mimeType', '') else 'png'}"
            f.write_bytes(base64.b64decode(c["data"]))
            pictures.append(str(f))
    text = "\n".join(texts)
    if r.get("isError"):
        raise ValueError(text[:1500] or f"{name} failed")
    try:
        v = json.loads(text) if text else r.get("structuredContent")
    except ValueError:
        v = text
    if pictures:
        return {"picture": pictures[0], **({"pictures": pictures} if len(pictures) > 1 else {}), **({"answer": v} if v else {})}
    return v


# ---- servers that keep their tools in named sets (Unreal): list_toolsets, describe_toolsets, call_tool ----
PY = "editor_toolset.toolsets.python_scripting.PythonScriptingTools"


def sets(app: str, url: str) -> dict:
    """{set name: first line}, or {} when the server simply lists its tools."""
    if "sets" not in _open.get(url, {}):
        names = {t["name"] for t in tools(app, url)}
        text = call(app, url, "list_toolsets") if {"list_toolsets", "call_tool"} <= names else ""
        _open[url]["sets"] = dict(re.findall(r"^- ([\w]+(?:\.[\w]+)+): (.*)$", str(text), re.M))
    return _open[url]["sets"]


def help(app: str, url: str, ask: str = "") -> list:
    """Without ask: everything in one line each. A set's name: its tools. A tool: its arguments. Words: what matches them."""
    kits = sets(app, url)
    if not kits:
        rows = tools(app, url)
        if not ask:
            return [brief(t) for t in rows]
        if one := [t for t in rows if t["name"] == ask]:
            return [{"name": ask, "about": one[0].get("description", ""), "args": one[0].get("inputSchema", {}).get("properties", {}), "need": one[0].get("inputSchema", {}).get("required", [])}]
        return [brief(t) for t in rows if all(w in (t["name"] + " " + t.get("description", "")).lower() for w in ask.lower().split())]
    if not ask:
        return ["Sets of tools; ask again with a set's name or with words."] + [f"{k}: {v[:80]}" for k, v in kits.items()]
    if ask in kits:
        found = call(app, url, "describe_toolsets", {"toolset_names": [ask]})["toolsets"][ask]
        return [found.get("description", "")] + [f"{t['name']}{'' if reads(t) or (t.get('annotations') or {}).get('accessMode') == 'read' else ' [changes]'}: {t['description'].splitlines()[0][:140]}" for t in found["tools"]]
    if ask.rpartition(".")[0] in kits:
        t = call(app, url, "describe_tools", {"tool_names": [ask]})["tools"].get(ask)
        return [{"name": ask, "about": t["description"], "args": t["inputSchema"].get("properties", {}), "need": t["inputSchema"].get("required", [])}] if t else []
    return [f"{k}: {v[:140]}" for k, v in kits.items() if any(w in (k + " " + v).lower() for w in ask.lower().split())]


def has(app: str, url: str, name: str) -> bool:
    kits = sets(app, url)
    return name.rpartition(".")[0] in kits if kits else any(t["name"] == name for t in tools(app, url))


def do(app: str, url: str, name: str, args: dict | None = None, timeout: float = 600):
    if not sets(app, url):
        return call(app, url, name, args, timeout)
    kit, _, tool = name.rpartition(".")
    r = call(app, url, "call_tool", {"toolset_name": kit, "tool_name": tool, "arguments": args or {}}, timeout)
    return r["returnValue"] if isinstance(r, dict) and set(r) == {"returnValue"} else r
