"""One index over every 3D library: Poly Haven and ambientCG online (free, public domain), and every library on this PC: Blender's own asset
libraries, packs like Botaniq or Traffiq, folders of photo textures and skies, bought or free.

    rows = find("old mossy brick", "texture")      kinds: texture, material (ready made), sky, model, nodes
    info("brick_wall_006")                         where it is, real size, sizes on offer
    texture(name, "2k") sky(name, "4k") model(name)   -> files, fetched when they are not here yet

Powered by Poly Haven. Online files are kept in HOME and never loaded twice. Only the standard library here, so the connector and Blender's
own Python can both use it; what needs Blender is in assets.py. HOME is set by whoever calls."""

import hashlib
import io
import json
import os
import re
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

HOME = os.environ.get("STUDIO_LIBRARY") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "library")
ONLINE = ("polyhaven", "ambientcg")  # what may be asked, config/library.yaml
API, ACG, AGENT = "https://api.polyhaven.com", "https://ambientcg.com/api/v2", "studio-modeling/1.0"
HOSTS = ("https://api.polyhaven.com/", "https://dl.polyhaven.org/", "https://cdn.polyhaven.com/", "https://ambientcg.com/", "https://acg-media.struffelproductions.com/", "https://acg-download.struffelproductions.com/")
KINDS = {"texture": "textures", "sky": "hdris", "model": "models"}  # as Poly Haven calls them
STEPS = ("1k", "2k", "4k", "8k", "16k")
PICTURE = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".exr", ".tga", ".webp")
PARTS = {"color": r"basecolou?r|base_colou?r|albedo|diffuse|diff|colou?r|col", "rough": r"roughness|rough|rgh", "metal": r"metalness|metallic|metal|mtl", "normal": r"normalgl|nor_gl|normal|nor|nrm|nrml", "height": r"displacement|height|disp|bump", "ao": r"ambientocclusion|ambient_occlusion|occlusion|ao", "arm": r"arm|orm"}


class Missing(ValueError):
    pass


def fetch(url, timeout=60):
    if not url.startswith(HOSTS):
        raise Missing(f"not an address of the free libraries: {url}")
    for go in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=timeout) as r:
                return r.read()
        except OSError as e:
            if getattr(e, "code", 0) == 404:
                raise Missing(f"nothing at {url}") from None
            if go == 2:
                raise Missing(f"the online library does not answer ({e}). Without internet only what is in the library already can be used.") from None
            time.sleep(1 + go * 2)


def _kept(name, url, days):
    """An answer of theirs, kept for some days; an old one is better than none."""
    f = os.path.join(HOME, "catalogue", *name.split("/")) + ".json"; os.makedirs(os.path.dirname(f), exist_ok=True)
    if os.path.exists(f) and time.time() - os.path.getmtime(f) < days * 86400:
        return json.load(open(f, encoding="utf-8"))
    try:
        d = json.loads(fetch(url))
    except Missing:
        if os.path.exists(f):
            return json.load(open(f, encoding="utf-8"))
        raise
    json.dump(d, open(f + ".new", "w", encoding="utf-8")); os.replace(f + ".new", f); return d


# ---------- the shelves ----------
_rows = {}


def haven():
    out = []
    for kind, theirs in KINDS.items():
        for name, a in _kept("polyhaven " + theirs, f"{API}/assets?t={theirs}", 7).items():
            d = [round(x / 1000, 3) for x in a.get("dimensions", [])]
            out.append({"name": name, "kind": kind, "from": "Poly Haven", "about": a["name"], "tags": a.get("tags", []) + a.get("categories", []), "words": f"{a.get('category', '')} {a.get('description', '')}", "used": a.get("download_count", 0),
                        "tile_m": d[0] if kind == "texture" and d else None, "size_m": d if kind == "model" else None, "tris": a.get("polycount"), "picture": a.get("thumbnail_url")})
    return out


def ambient():
    """ambientCG: photo textures and skies, public domain."""
    out, page = [], lambda i: _kept(f"ambientcg/{i}", f"{ACG}/full_json?type=Material,HDRI&sort=Alphabet&limit=250&offset={i * 250}&include=labelData,technicalData,previewData,statisticsData,downloadData", 7)
    first = page(0)
    with ThreadPoolExecutor(5) as pool:
        pages = [first, *pool.map(page, range(1, -(-first["numberOfResults"] // 250)))]
    for d in pages:
        for a in d["foundAssets"]:
            zips = {}
            for folder in (a.get("downloadFolders") or {}).values():
                kinds_ = folder["downloadFiletypeCategories"]
                for z in (kinds_.get("zip", {}).get("downloads", []) if isinstance(kinds_, dict) else ()):
                    m = re.match(r"(\d+)K(?:-JPG)?$", z["attribute"])
                    if m:
                        zips[m[1] + "k"] = z["downloadLink"]
            if zips:
                out.append({"name": a["assetId"], "kind": "sky" if a["dataType"] == "HDRI" else "texture", "from": "ambientCG", "about": a.get("displayName") or a["assetId"], "tags": [x for x in a.get("tags", []) if not x.isdigit()], "words": a.get("displayCategory") or "", "used": a.get("downloadCount", 0) or 0,
                            "tile_m": (a.get("dimensionX") or 0) / 100 or None, "picture": (a.get("previewImage") or {}).get("256-PNG"), "zips": zips})
    return out


def own():
    f = os.path.join(HOME, "own libraries.json"); return json.load(open(f, encoding="utf-8"))["rows"] if os.path.exists(f) else []


def rows(kind=None):
    """Everything on every shelf. Without internet: what is on this PC."""
    for name, load in (("own", own), ("haven", haven), ("ambient", ambient)):
        if {"haven": "polyhaven", "ambient": "ambientcg"}.get(name, "own") not in ("own", *ONLINE):
            _rows[name] = []
        if name not in _rows:
            try:
                _rows[name] = load()
            except Missing:
                _rows[name] = []
    if not _rows.get("told apart"):
        taken = {r["name"].lower() for n in ("haven", "ambient") for r in _rows[n]}
        for r in _rows["own"]:  # one name, two things: the one on this PC carries its shelf
            if r["name"].lower() in taken:
                r["name"] = f"{r['name']} ({r['from']})"
        _rows["told apart"] = True
    return [r for n in ("own", "haven", "ambient") for r in _rows[n] if not kind or r["kind"] == kind]


def shelves():
    out = {}
    for r in rows():
        out.setdefault(r["from"], {}).setdefault(r["kind"], 0); out[r["from"]][r["kind"]] += 1
    return out


def info(name):
    name = name.strip('"'); hit = [r for r in rows() if r["name"] == name] or [r for r in rows() if r["name"].lower() == name.lower()]
    if not hit:
        near = [r["name"] for r in find(re.sub(r"[_\-]+", " ", name), "", 5)]; raise Missing(f"nothing called {name} in any library." + (f" Close: {', '.join(near)}." if near else "") + " Search with studio_library.")
    return hit[0]


def score(r, want):
    title = f" {r['about']} {re.sub(r'[_-]+', ' ', r['name'])} ".lower(); tags = " " + " ".join(r["tags"]).lower(); rest = " " + str(r.get("words", "")).lower(); got = []
    for w in want:
        q, part = rf"\b{re.escape(w)}(s|es)?\b", rf"\b{re.escape(w)}"; got.append(8 if re.search(q, title) else 5 if re.search(q, tags) else 3 if re.search(q, rest) else 2 if len(w) > 3 and re.search(part, title) else 0)
    return sum(g > 0 for g in got), sum(got)


def find(words, kind="texture", most=8, source=""):
    """The best matches from all shelves; what is on this PC first when two fit equally well."""
    want = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[a-z0-9]+", words.lower()) if len(w) > 1]; out = []
    for r in rows(kind or None):
        if source and source.lower() not in r["from"].lower():
            continue
        n, s = score(r, want)
        if want and n >= max(1, len(want) - 1):
            out.append((n, s, r["from"] not in ("Poly Haven", "ambientCG"), r.get("used") or 0, r["name"], r))
    out.sort(key=lambda x: x[:4], reverse=True); return [x[5] for x in out[:most]]


def short(r):
    d = {"name": r["name"], "from": r["from"], "about": r["about"]}
    for k, v in (("covers_m", r.get("tile_m")), ("size_m", r.get("size_m") and [round(x, 2) for x in r["size_m"]]), ("tris", r.get("tris")), ("tags", ", ".join(dict.fromkeys(r["tags"][:6])))):
        if v:
            d[k] = v
    return d


# ---------- libraries on this PC ----------
def scan(folders, listing=None):
    """Reads every folder and keeps the index. listing: what a Blender found in .blend files that carry no index of their own."""
    out, open_these = [], []
    for root in dict.fromkeys(os.path.normpath(f) for f in folders):
        for d, sub_, names in os.walk(root):
            low = [n.lower() for n in names]; packs = [n for n in names if re.match(r"mapr_.*index\.json$", n)]
            if packs:
                out += [r for n in packs for r in _pack(d, os.path.join(d, n))]; sub_[:] = []; continue
            sub_[:] = [s for s in sub_ if s.lower() not in ("previews", "icons", "python_deps", "__pycache__", ".git")]
            out += _pictures(d, names); open_these += [os.path.join(d, n) for n in names if n.lower().endswith(".blend")]
            for n in names:
                stem, e = os.path.splitext(n)
                if e.lower() in (".fbx", ".glb", ".gltf", ".obj"):
                    out.append({"name": stem, "kind": "model", "from": _shelf(d), "about": _words(stem), "tags": [], "words": _words(d), "file": os.path.join(d, n)})
    for f, found in (listing or {}).items():
        for typ, names in found.items():
            kind = {"materials": "material", "objects": "model", "collections": "model", "node_groups": "nodes", "worlds": "sky"}[typ]
            out += [{"name": n, "kind": kind, "from": _shelf(os.path.dirname(f)), "about": _words(n), "tags": [], "words": "", "file": f, "inside": [typ, n]} for n in names]
    seen = {}
    for r in out:  # two things of one name: the later one carries its shelf
        if r["name"] in seen:
            r["name"] = f"{r['name']} ({r['from']})"
        seen.setdefault(r["name"], r)
    out = list(seen.values())
    if listing is None and open_these:
        return out, open_these
    os.makedirs(HOME, exist_ok=True); json.dump({"folders": list(folders), "made": time.time(), "rows": out}, open(os.path.join(HOME, "own libraries.json"), "w", encoding="utf-8"), ensure_ascii=False); _rows.pop("own", None); _rows.pop("told apart", None); return out, []


def _words(s):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[_\-.]+", " ", os.path.basename(s))).strip()


def _shelf(d):
    return re.sub(r"[_ -]*(v?\d+(\.\d+)+|full)\b", "", os.path.basename(d.rstrip("\\/")), flags=re.I).strip(" _-") or os.path.basename(d)


def _pack(root, f):
    """Packs of polygoniq (Botaniq, Traffiq, Aquatiq...) come with an index: names, tags, real sizes, pictures."""
    d = json.load(open(f, encoding="utf-8")); out = []; place = lambda p: os.path.join(root, *p.split(":", 1)[1].split("/")); where = {a: c for c, xs in d.get("child_assets", {}).items() for a in xs}
    for k, m in d["asset_metadata"].items():
        data = next((d["asset_data"][x] for x in d["child_asset_data"].get(k, []) if x in d["asset_data"]), None); kind = {"blender_model": "model", "blender_material": "material", "blender_particle_system": "nodes", "blender_geometry_nodes": "nodes"}.get(m["type"])
        if not data or not kind:
            continue
        blend = place(data["primary_blend_file"]); n, t = m.get("numeric_parameters", {}), m.get("text_parameters", {}); size = [n.get(x) for x in ("width", "depth", "height")]
        out.append({"name": os.path.splitext(os.path.basename(blend))[0], "kind": kind, "from": (t.get("polygoniq_addon") or _shelf(root)).title(), "about": " ".join(x for x in (t.get("species_en"), m["title"]) if x), "tags": m.get("tags", []) + [where.get(k, "").rsplit("/", 1)[-1]], "words": " ".join(str(v) for a, v in t.items() if a.endswith("_en") or a in ("genus", "family", "species")),
                    "size_m": [round(x, 3) for x in size] if all(x is not None for x in size) else None, "tris": n.get("triangle_count_applied") or n.get("triangle_count"), "file": blend, "inside": [{"material": "materials"}.get(kind, "collections"), os.path.splitext(os.path.basename(blend))[0]], "picture": place(m["preview_file"]) if m.get("preview_file") else None})
    return out


def _pictures(d, names):
    """Photo textures (…_basecolor, …_roughness…) and skies in a plain folder."""
    sets, out = {}, []
    for n in names:
        stem, e = os.path.splitext(n); e = e.lower()
        if e not in PICTURE and e != ".hdr":
            continue
        for part, pat in PARTS.items():
            m = re.search(rf"(?:^|[_\-. ])({pat})(?=[_\-. ]|\d*k?$|$)", stem, re.I)
            if m and e != ".hdr":
                base = (stem[:m.start()] + re.sub(r"^[_\-. ]*\d+k\b", "", stem[m.end():], flags=re.I)).strip("_-. ") or os.path.basename(d); sets.setdefault(base, {}).setdefault(part, os.path.join(d, n)); break
        else:
            if e == ".hdr" or (e == ".exr" and os.path.getsize(os.path.join(d, n)) > 4e6):
                name = re.sub(r"[_\- ]*(exr|hdr|\d+k)$", "", stem, flags=re.I); look = next((os.path.join(d, x) for x in names if x.lower().startswith(name.lower()) and re.search(r"thumb|low|preview", x, re.I)), None)
                out.append({"name": name, "kind": "sky", "from": _shelf(d), "about": _words(name), "tags": ["sky"], "words": _words(d), "file": os.path.join(d, n), "picture": look})
    return out + [{"name": b, "kind": "texture", "from": _shelf(d), "about": _words(b), "tags": [], "words": _words(d), "maps": m} for b, m in sets.items() if "color" in m and len(m) > 1]


# ---------- fetching ----------
def files(name):
    return _kept("files/" + name, f"{API}/files/{name}", 30)


def _bring(jobs):
    """[(address, fingerprint, place)]: loads what is not there yet, several at a time, and checks each."""
    todo = [j for j in jobs if not os.path.exists(j[2])]

    def one(j):
        url, md5, place = j; data = fetch(url, 180)
        if md5 and hashlib.md5(data).hexdigest() != md5:
            raise Missing(f"{os.path.basename(place)} arrived damaged; nothing was kept. Try again.")
        os.makedirs(os.path.dirname(place), exist_ok=True); part = f"{place}.{os.getpid()}.part"; open(part, "wb").write(data); os.replace(part, place); return len(data)
    with ThreadPoolExecutor(5) as p:
        return sum(p.map(one, todo))


def step(px, most="8k"):
    """The smallest size that has this many pixels."""
    top = STEPS.index(most); return next((s for i, s in enumerate(STEPS) if int(s[:-1]) * 1024 >= px * .92 or i == top), most)


def best(d, res):
    """That size, or the largest there is below it."""
    have = [s for s in STEPS if s in d]; return res if res in d else max((s for s in have if STEPS.index(s) <= STEPS.index(res)), key=STEPS.index, default=have[0])


def wanted(name, kind):
    r = info(name)
    if r["kind"] != kind:
        raise Missing(f"{r['name']} is a {r['kind']}, not a {kind}")
    return r


def texture(name, res="1k"):
    """-> {"color": path, "rough": .., "height": ..}, metres one tile covers, size taken ("own" when there is only one)"""
    r = wanted(name, "texture"); name = r["name"]
    if r.get("maps"):
        return dict(r["maps"]), r.get("tile_m") or 2.0, "own"
    if r["from"] == "ambientCG":
        took = best(r["zips"], res); d = os.path.join(HOME, "ambientCG", name, took)
        if not os.path.isdir(d) or not os.listdir(d):
            unzip(fetch(r["zips"][took], 180), d)
        maps = _pictures(d, os.listdir(d)); return (next(x["maps"] for x in maps if x["kind"] == "texture") if any(x["kind"] == "texture" for x in maps) else {"color": next(os.path.join(d, x) for x in os.listdir(d) if x.lower().endswith(PICTURE))}), r.get("tile_m") or 2.0, took
    f, out, jobs, took = files(name), {}, [], res
    for part, m, ext in (("color", "Diffuse", "jpg"), ("arm", "arm", "jpg"), ("rough", "Rough", "jpg"), ("height", "Displacement", "exr"), ("normal", "nor_gl", "exr")):
        if m in f and not (part == "rough" and "arm" in out):
            took = best(f[m], res); q = f[m][took]; e = ext if ext in q else next(iter(q)); p = os.path.join(HOME, "Poly Haven", "textures", name, took, f"{name}_{m}.{e}"); jobs.append((q[e]["url"], q[e].get("md5"), p)); out[part] = p
    _bring(jobs); return out, r["tile_m"] or 2.0, took


def unzip(data, folder):
    """Only pictures, and only into that folder."""
    part = folder + ".part"; os.makedirs(part, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for i in z.infolist():
            n = os.path.basename(i.filename)
            if n.lower().endswith(PICTURE + (".hdr",)) and "normaldx" not in n.lower() and i.file_size < 2e9:
                open(os.path.join(part, n), "wb").write(z.read(i))
    if os.path.isdir(folder):
        for n in os.listdir(part):
            os.replace(os.path.join(part, n), os.path.join(folder, n))
        os.rmdir(part)
    else:
        os.replace(part, folder)


def sky(name, res="2k"):
    r = wanted(name, "sky"); name = r["name"]
    if r.get("file"):
        return r["file"], "own"
    if r["from"] == "ambientCG":
        took = best(r["zips"], res); d = os.path.join(HOME, "ambientCG", name, took)
        if not os.path.isdir(d) or not os.listdir(d):
            unzip(fetch(r["zips"][took], 180), d)
        return next(os.path.join(d, x) for x in os.listdir(d) if x.lower().endswith((".exr", ".hdr"))), took
    f = files(name)["hdri"]; took = best(f, res); p = os.path.join(HOME, "Poly Haven", "skies", name, f"{name}_{took}.hdr"); _bring([(f[took]["hdr"]["url"], f[took]["hdr"].get("md5"), p)]); return p, took


def model(name, res="1k"):
    """The Blender file once, its textures in the size asked for, beside it. -> path of the file, size taken"""
    r = wanted(name, "model"); name = r["name"]
    if r.get("file"):
        return r["file"], "own"
    f = files(name)["blend"]; base = os.path.join(HOME, "Poly Haven", "models", name); one = f[best(f, "1k")]["blend"]; took = best(f, res)
    _bring([(one["url"], one.get("md5"), os.path.join(base, name + ".blend"))] + [(x["url"], x.get("md5"), _inside(base, n)) for k in dict.fromkeys((best(f, "1k"), took)) for n, x in f[k]["blend"]["include"].items()]); return os.path.join(base, name + ".blend"), took


def _inside(base, name):
    p = os.path.normpath(os.path.join(base, name))
    if not p.startswith(os.path.normpath(base) + os.sep):
        raise Missing(f"odd file name from an online library: {name}")
    return p


def pack(name, res="2k", form=""):
    """For other apps: the files themselves in one folder. form: gltf, fbx, usd, blend for models; textures and skies come as pictures."""
    r = info(name); name = r["name"]
    if r["kind"] == "texture":
        out, tile, took = texture(name, res)
        if r["from"] == "Poly Haven":
            dx = files(name).get("nor_dx", {}).get(took, {})
            if dx:
                e = "png" if "png" in dx else next(iter(dx)); p = os.path.join(os.path.dirname(out["color"]), f"{name}_nor_dx.{e}"); _bring([(dx[e]["url"], dx[e].get("md5"), p)]); out["normal for Unreal"] = p
        return {"files": out, "one_tile_covers_m": round(tile, 3), "res": took}
    if r["kind"] == "sky":
        p, took = sky(name, res); return {"files": {"sky": p}, "res": took}
    if r.get("file"):
        return {"files": {os.path.splitext(r["file"])[1][1:]: r["file"]}, "inside": r.get("inside"), "note": "a file of the user's own library: use it, never change it"}
    f = files(name); form = form or ("gltf" if "gltf" in f else "fbx")
    if form not in f:
        raise Missing(f"{name} comes as {', '.join(k for k in ('blend', 'gltf', 'fbx', 'usd') if k in f)}")
    took = best(f[form], res); q = f[form][took][form]; base = os.path.join(HOME, "Poly Haven", "models", name, f"{form} {took}"); main = os.path.join(base, f"{name}.{form}"); _bring([(q["url"], q.get("md5"), main)] + [(x["url"], x.get("md5"), _inside(base, n)) for n, x in q.get("include", {}).items()]); return {"files": {form: main}, "res": took, "size_m": r["size_m"]}


def pictures(found, folder):
    """Small preview pictures of these rows, in order, as 00.png, 01.png... Those without one are left out of the answer."""
    os.makedirs(folder, exist_ok=True); out = []

    def one(i, r):
        u = r.get("picture")
        if not u:
            return None
        if u.startswith("http"):
            u = re.sub(r"format=\w+", "format=png", u).replace("width=256", "width=320").replace("height=256", "height=320"); data, e = fetch(u), ".png"
        else:
            if not os.path.exists(u):
                return None
            data, e = open(u, "rb").read(), os.path.splitext(u)[1]
        p = os.path.join(folder, f"{i:02d}{e}"); open(p, "wb").write(data); return p
    with ThreadPoolExecutor(6) as pool:
        out = list(pool.map(lambda x: one(*x), enumerate(found)))
    pictures.last = out; return out
