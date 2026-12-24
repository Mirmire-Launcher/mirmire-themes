#!/usr/bin/env python3
"""Checks everything in themes/, addons/ and linked/ and builds what Mirmire downloads: dist/index.json, one ZIP per
hosted theme or add-on, and small previews.

    python3 tools/build.py            check and build into dist/
    python3 tools/build.py --check    check only (what a pull request runs)

No dependencies beyond Python 3.8.
"""
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

MAX_BYTES = 95 * 1024 * 1024  # a hosted theme or add-on (GitHub takes files up to 100 MB); bigger ones can be shared as a ZIP instead
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
IMAGES = {"png", "webp", "jpg", "jpeg"}
# Files a theme or icon pack uses; anything else (apps, archives, scripts) doesn't belong in one.
EXTENSIONS = IMAGES | {"json", "md", "txt", "svg", "gif", "mp4", "webm", "wav", "ogg", "opus", "mp3", "m4a", "flac", "ttf", "otf"}
# The converters Mirmire has for things this catalog lists without hosting (see linked/).
BUILDERS = {"iconic": "theme", "console-icon-pack": "icons"}
# Names Mirmire matches an icon file to a console by (its own, ES-DE's, and the GarlicOS / MinUI / muOS short ones).
CONSOLES = set("""atari2600 2600 atari atari7800 7800 atarilynx lynx nes fc famicom snes sfc superfamicom n64 gb gameboy gbc
gameboycolor gba gameboyadvance mastersystem ms sms megadrive md genesis gamegear gg sega32x 32x segacd megacd saturn pcengine
pce tg16 pcenginecd pcecd tg16cd ngp ngpc wonderswan ws wonderswancolor wsc psx ps ps1 playstation dreamcast dc nds ds psp ps2
playstation2 ps3 playstation3 steam steamdeck dos msdos dosbox pc exodos gc gamecube wii n3ds 3ds psvita vita wiiu switch nsw
xbox xbox360 x360 android ports streaming arcade mame neogeo scummvm""".split())
PREVIEW_ORDER = ["snes", "psx", "n64", "megadrive", "gba", "dreamcast", "nes", "ps2"]
SWATCH = ["primary", "onPrimary", "secondary", "background", "surface", "onSurface", "surfaceVariant", "onSurfaceVariant"]


def read(path: Path, problems):
    if not path.is_file():
        problems.append(f"{path.name} is missing")
        return None
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        problems.append(f"{path.name} isn't valid JSON: {e}")
        return None
    if not isinstance(m, dict):
        problems.append(f"{path.name} must be an object")
        return None
    return m


def text(m, key, problems, limit=400, required=True):
    v = m.get(key)
    if v is None:
        if required:
            problems.append(f'"{key}" is missing')
    elif not isinstance(v, str) or not v.strip() or len(v) > limit:
        problems.append(f'"{key}" must be text of at most {limit} characters')
    return v if isinstance(v, str) else None


def common(m, name, problems):
    """The fields every entry has: an id that matches its folder or file, a name, who made it, and what it is."""
    pid = text(m, "id", problems, limit=48)
    if pid is not None and not ID.match(pid):
        problems.append('"id" must be lowercase letters, numbers and dashes')
    if pid is not None and pid != name:
        problems.append(f"the folder or file must be named after the id: {pid}")
    text(m, "name", problems, limit=40)
    text(m, "author", problems, limit=80)
    text(m, "description", problems)


def files_of(folder: Path, problems):
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    total = 0
    for f in files:
        rel = f.relative_to(folder).as_posix()
        if f.is_symlink():
            problems.append(f"{rel} is a link; add the file itself")
        if any(part.startswith(".") for part in f.relative_to(folder).parts):
            problems.append(f"{rel} is a hidden file; remove it")
        elif f.suffix.lower().lstrip(".") not in EXTENSIONS:
            problems.append(f"{rel}: .{f.suffix.lstrip('.')} files can't go in a theme or add-on")
        total += f.stat().st_size
    if total > MAX_BYTES:
        problems.append(f"it is {total // 1024 // 1024} MB; the limit here is {MAX_BYTES // 1024 // 1024} MB")
    return files


def stem(path: Path):
    return re.sub(r"[_-]alt$", "", path.stem.split("@")[0].lower())


def check_theme(folder: Path):
    problems = []
    m = read(folder / "theme.json", problems)
    if m is None:
        return None, [], problems
    common(m, folder.name, problems)
    if m.get("version", 1) != 1:
        problems.append('"version" is the theme format and must be 1')
    colors = m.get("colors", {})
    if not isinstance(colors, dict) or not colors:
        problems.append('"colors" needs at least one color, such as "primary"')
    else:
        for k, v in colors.items():
            if not isinstance(v, str) or not COLOR.match(v):
                problems.append(f'"colors.{k}" must be a color like "#7C9CFF"')
    bp = m.get("bigPicture")
    if bp is not None and (not isinstance(bp, str) or not ID.match(bp)):
        problems.append('"bigPicture" is the id of a Big Picture in the plugin catalog, such as "frost"')
    style = m.get("style", {})
    if isinstance(style, dict) and "glass" in style and not isinstance(style["glass"], bool):
        problems.append('"style.glass" is true or false')
    return m, files_of(folder, problems), problems


def check_addon(folder: Path):
    problems = []
    m = read(folder / "pack.json", problems)
    if m is None:
        return None, [], problems
    common(m, folder.name, problems)
    files = files_of(folder, problems)
    icons = [f for f in files if f.suffix.lower().lstrip(".") in IMAGES and (stem(f) in CONSOLES or f.relative_to(folder).as_posix() in (m.get("icons") or {}).values())]
    if len(icons) < 3:
        problems.append("an icon pack needs icons for at least three consoles, named after them (snes.png, psx.png, n64.png…) or listed in \"icons\"")
    return m, files, problems


def check_linked(path: Path):
    problems = []
    m = read(path, problems)
    if m is None:
        return None, problems
    common(m, path.stem, problems)
    builder = m.get("builder")
    if builder not in BUILDERS:
        problems.append(f'"builder" must be one Mirmire has: {", ".join(sorted(BUILDERS))}. A new one needs a change to Mirmire first')
    elif m.get("kind") != BUILDERS[builder]:
        problems.append(f'"kind" must be "{BUILDERS[builder]}" for this builder')
    if not str(m.get("source", "")).startswith("https://"):
        problems.append('"source" must be the https address of where it comes from')
    if not isinstance(m.get("megabytes"), int) or m["megabytes"] < 1:
        problems.append('"megabytes" must say about how much is downloaded')
    text(m, "credit", problems, limit=600)
    return m, problems


def pack(folder: Path, files, target: Path):
    """A ZIP that comes out the same for the same files, so its checksum only changes when the content does."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            info = zipfile.ZipInfo(f.relative_to(folder).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, f.read_bytes())


def hosted(m, kind, folder, files, extra):
    target = DIST / f"{m['id']}.zip"
    pack(folder, files, target)
    data = target.read_bytes()
    return {"id": m["id"], "name": m["name"], "author": m["author"], "description": m["description"], "kind": kind,
            "zip": target.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "screenshots": screenshots(m), **extra}


def icon(m):
    """The picture beside its name in Mirmire's list: icons/<id>.png (or .webp, .jpg), a full square that Mirmire rounds.
    It stays out of the ZIP. Without one the list shows a theme's colors as dots."""
    found = next((f for t in ("png", "webp", "jpg") if (f := ROOT / "icons" / f"{m['id']}.{t}").is_file()), None)
    if not found:
        return {}
    name = f"previews/{found.name}"
    (DIST / name).write_bytes(found.read_bytes())
    return {"previews": [name]}


def screenshots(m):
    """Its pictures: screenshots/<id>.jpg, then <id>-2.jpg, <id>-3.jpg and so on. Mirmire shows them before it's installed."""
    name = re.compile(re.escape(m["id"]) + r"(-[2-6])?\.(png|jpe?g|webp)")
    files = sorted((f for f in (ROOT / "screenshots").glob("*") if name.fullmatch(f.name)), key=lambda f: f.stem) if (ROOT / "screenshots").is_dir() else []
    for f in files:
        (DIST / "screenshots" / f.name).write_bytes(f.read_bytes())
    return [f"screenshots/{f.name}" for f in files]


def main():
    only_check = "--check" in sys.argv[1:]
    entries, failed, ids = [], False, set()
    if not only_check:
        (DIST / "previews").mkdir(parents=True, exist_ok=True)
        (DIST / "screenshots").mkdir(exist_ok=True)
        for old in list(DIST.glob("*.zip")) + list((DIST / "previews").iterdir()) + list((DIST / "screenshots").iterdir()):
            old.unlink()

    def report(where, problems, m):
        nonlocal failed
        if m and m.get("id") in ids:
            problems.append(f'the id "{m["id"]}" is used twice')
        if problems:
            failed = True
            print(f"{where}:")
            for p in problems:
                print(f"  - {p}")
            return False
        ids.add(m["id"])
        print(f"{where}: ok")
        return True

    for folder in sorted(p for p in (ROOT / "themes").iterdir() if p.is_dir()) if (ROOT / "themes").is_dir() else []:
        m, files, problems = check_theme(folder)
        if not report(f"themes/{folder.name}", problems, m) or only_check:
            continue
        colors = {k: m["colors"][k] for k in SWATCH if k in m.get("colors", {})}
        preview = next((f for f in files if f.stem.lower() == "preview" and f.suffix.lower().lstrip(".") in IMAGES), None)
        extra = {"dark": bool(m.get("dark", True)), "colors": colors}
        if m.get("bigPicture"):
            extra["bigPicture"] = m["bigPicture"]
        if preview:
            name = f"previews/{m['id']}{preview.suffix.lower()}"
            (DIST / name).write_bytes(preview.read_bytes())
            extra["previews"] = [name]
        extra |= icon(m)
        entries.append(hosted(m, "theme", folder, files, extra))

    for folder in sorted(p for p in (ROOT / "addons").iterdir() if p.is_dir()) if (ROOT / "addons").is_dir() else []:
        m, files, problems = check_addon(folder)
        if not report(f"addons/{folder.name}", problems, m) or only_check:
            continue
        by_console = {stem(f): f for f in files if f.suffix.lower().lstrip(".") in IMAGES and stem(f) in CONSOLES}
        shown = [c for c in PREVIEW_ORDER if c in by_console][:4] or sorted(by_console)[:4]
        previews = []
        for c in shown:
            name = f"previews/{m['id']}-{c}{by_console[c].suffix.lower()}"
            (DIST / name).write_bytes(by_console[c].read_bytes())
            previews.append(name)
        entries.append(hosted(m, "icons", folder, files, {"consoles": len(by_console), "previews": previews, "included": bool(m.get("included", False))}))

    for path in sorted((ROOT / "linked").glob("*.json")) if (ROOT / "linked").is_dir() else []:
        m, problems = check_linked(path)
        if not report(f"linked/{path.name}", problems, m) or only_check:
            continue
        entries.append({"id": m["id"], "name": m["name"], "author": m["author"], "description": m["description"], "kind": m["kind"],
                        "builder": m["builder"], "source": m["source"], "megabytes": m["megabytes"], "credit": m["credit"], "screenshots": screenshots(m), **icon(m)})

    if failed:
        sys.exit(1)
    if not only_check:
        (DIST / "index.json").write_text(json.dumps({"entries": entries}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"dist/index.json: {len(entries)} entries")


if __name__ == "__main__":
    main()
