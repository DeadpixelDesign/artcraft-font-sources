#!/usr/bin/env python3
"""Build ArtCraft craft-font-index schema 1.2 indexes from open font sources."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config" / "sources.json"
OUT = ROOT / "indexes"
SCHEMA, VERSION = 1, "1.2"
ALLOW = {"OFL": "SIL Open Font License", "APACHE2": "Apache License", "UFL": "Ubuntu Font Licence"}
FONT_EXTENSIONS = {".ttf", ".otf", ".ttc"}
USER_AGENT = "DeadpixelDesign-artcraft-font-index/1.0 (license-verified metadata generator)"
SCRIPTS = [(0x0041, 0x024F, "Latn"), (0x0370, 0x03FF, "Grek"), (0x0400, 0x052F, "Cyrl"), (0x0590, 0x05FF, "Hebr"), (0x0600, 0x08FF, "Arab"), (0x0900, 0x097F, "Deva"), (0x0980, 0x09FF, "Beng"), (0x0E00, 0x0E7F, "Thai"), (0x3040, 0x30FF, "Jpan"), (0x3400, 0x9FFF, "Hani"), (0xAC00, 0xD7AF, "Hang")]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def request(url: str, *, accept: str = "*/*", attempts: int = 3) -> bytes:
    if not url.startswith("https://"):
        raise ValueError(f"refusing non-HTTPS URL: {url}")
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            headers = {"User-Agent": USER_AGENT, "Accept": accept}
            token = os.environ.get("GITHUB_TOKEN")
            if token and urllib.parse.urlsplit(url).hostname == "api.github.com":
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}: {url}")
                return response.read()
        except Exception as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"failed to fetch {url}: {last}")


def json_request(url: str):
    return json.loads(request(url, accept="application/vnd.github+json, application/json"))


def normalize_license(data: bytes) -> str | None:
    text = data.decode("utf-8", "replace").lower()
    if "sil open font license" in text or "open font license" in text and "font software" in text:
        return "OFL"
    if "ubuntu font licence" in text or "ubuntu font license" in text:
        return "UFL"
    if "apache license" in text and ("version 2.0" in text or "apache-2.0" in text):
        return "APACHE2"
    return None


def license_names(data: bytes) -> list[str]:
    text = data.decode("utf-8", "replace")
    match = re.search(r"Reserved Font Name[s]?\s*[:\"]?\s*([^\n\r]+)", text, re.I)
    if not match:
        match = re.search(r"with Reserved Font Names?\s+(.+?)(?:\.|\n)", text, re.I)
    if not match:
        return []
    return sorted({x.strip(" \t\"'.,;") for x in re.split(r",|\band\b", match.group(1)) if x.strip(" \t\"'.,;")})


def name(font: TTFont, ids: tuple[int, ...]) -> str:
    table = font["name"]
    for name_id in ids:
        values = [r.toUnicode().strip() for r in table.names if r.nameID == name_id]
        values = [v for v in values if v]
        if values:
            return sorted(values, key=lambda x: (not x.isascii(), x))[0]
    return ""


def script_codes(font: TTFont) -> list[str]:
    try:
        cmap = set(font.getBestCmap() or {})
    except Exception:
        return ["Zsym"]
    counts = {code: sum(lo <= cp <= hi for cp in cmap) for lo, hi, code in SCRIPTS}
    found = [code for code, count in counts.items() if count >= 10]
    if found:
        return sorted(found)
    return ["Zsym"]


def font_category(font: TTFont) -> str:
    try:
        family_class = font["OS/2"].sFamilyClass >> 8
        if family_class == 8:
            return "SANS_SERIF"
        if family_class in {1, 2, 3, 4, 5, 6, 7}:
            return "SERIF"
    except Exception:
        pass
    return "DISPLAY"


def parse_font(data: bytes, path: str) -> tuple[dict, str, str, list[str], str] | None:
    try:
        from fontTools.ttLib import TTFont
        font = TTFont(io.BytesIO(data), lazy=True, recalcTimestamp=False)
        family = name(font, (16, 1))
        if not family:
            return None
        subfamily = name(font, (17, 2)) or "Regular"
        ps = name(font, (6,))
        designer = name(font, (9,))
        style = "italic" if "italic" in subfamily.lower() or "oblique" in subfamily.lower() else "normal"
        weight = int(getattr(font.get("OS/2"), "usWeightClass", 400))
        width = 100
        axes = []
        instances = []
        if "fvar" in font:
            fvar = font["fvar"]
            axes = [{"tag": axis.axisTag, "min": float(axis.minValue), "max": float(axis.maxValue)} for axis in fvar.axes]
            for inst in fvar.instances:
                coordinates = {axis.axisTag: float(inst.coordinates[axis.axisTag]) for axis in fvar.axes}
                inst_name = font["name"].getDebugName(inst.subfamilyNameID) or ""
                instances.append({"name": inst_name, "coordinates": coordinates})
            if "wght" in [axis["tag"] for axis in axes]:
                axis = next(a for a in fvar.axes if a.axisTag == "wght")
                weight = int(axis.defaultValue)
            if "wdth" in [axis["tag"] for axis in axes]:
                axis = next(a for a in fvar.axes if a.axisTag == "wdth")
                width = int(axis.defaultValue)
        file = {"path": path, "size": len(data), "sha256": sha(data), "style": style, "weight": max(1, min(1000, weight)), "axes": axes, "postscript": [ps] if ps else []}
        if width != 100:
            file["width"] = width
        if instances:
            file["instances"] = instances
        scripts = script_codes(font)
        category = font_category(font)
        font.close()
        return file, family, subfamily, scripts, json.dumps({"designer": designer, "category": category})
    except ImportError as exc:
        raise RuntimeError("fontTools is required to inspect fonts; install requirements.txt") from exc
    except Exception as exc:
        print(f"skip unparseable font {path}: {exc}", file=sys.stderr)
        return None


def safe_path(path: str) -> bool:
    return all(part not in {"", ".", ".."} for part in path.split("/")) and not path.startswith("/")


def github_json(url: str):
    return json_request(url)


def org_repositories(org: str) -> list[dict]:
    repos: list[dict] = []
    for page in range(1, 4):
        data = github_json(f"https://api.github.com/orgs/{urllib.parse.quote(org)}/repos?per_page=100&page={page}&type=public")
        if not isinstance(data, list) or not data:
            break
        repos.extend(data)
    return repos


def matching_repos(org: str, limit: int) -> list[dict]:
    items = org_repositories(org)
    items = [r for r in items if not r.get("archived") and not r.get("fork")]
    items = [r for r in items if re.search(r"font|typeface|type foundry|typograph", f"{r.get('name','')} {r.get('description','')}", re.I)]
    return sorted(items, key=lambda r: r["name"].lower())[:limit]


def repo_revision(org: str, repo: str, branch: str) -> str:
    data = github_json(f"https://api.github.com/repos/{org}/{repo}/commits/{urllib.parse.quote(branch, safe='')}")
    return data["sha"]


def repo_tree(org: str, repo: str, revision: str) -> list[dict]:
    data = github_json(f"https://api.github.com/repos/{org}/{repo}/git/trees/{revision}?recursive=1")
    if data.get("truncated"):
        print(f"warning: truncated repository tree: {org}/{repo}", file=sys.stderr)
    return data.get("tree", [])


def raw_url(repo: str, revision: str, path: str) -> str:
    return "https://raw.githubusercontent.com/" + repo + "/" + revision + "/" + "/".join(urllib.parse.quote(p, safe="-._~") for p in path.split("/"))


def candidate_license(tree: list[dict]) -> str | None:
    names = {"ofl.txt", "license.txt", "licence.txt", "license", "licence", "ufl.txt", "apache-2.0.txt"}
    candidates = [item["path"] for item in tree if item.get("type") == "blob" and Path(item["path"]).name.lower() in names]
    return sorted(candidates, key=lambda p: ("ofl" not in p.lower(), p.count("/"), p.lower()))[0] if candidates else None


def build_repo_family(source: dict, repo_info: dict) -> tuple[list[dict], str] | None:
    org, repo = repo_info["owner"]["login"], repo_info["name"]
    branch = repo_info.get("default_branch") or "main"
    try:
        revision = repo_revision(org, repo, branch)
        tree = repo_tree(org, repo, revision)
    except Exception as exc:
        print(f"skip repository {org}/{repo}: {exc}", file=sys.stderr)
        return None
    lic_path = candidate_license(tree)
    if not lic_path:
        return None
    try:
        license_bytes = request(raw_url(f"{org}/{repo}", revision, lic_path))
    except Exception as exc:
        print(f"skip license {org}/{repo}/{lic_path}: {exc}", file=sys.stderr)
        return None
    license_id = normalize_license(license_bytes)
    if license_id not in ALLOW:
        print(f"exclude {org}/{repo}: license is unverified or non-redistributable", file=sys.stderr)
        return None
    fonts = [x for x in tree if x.get("type") == "blob" and Path(x["path"]).suffix.lower() in FONT_EXTENSIONS and safe_path(x["path"])]
    families: dict[str, dict] = {}
    for node in fonts[:120]:
        path = node["path"]
        try:
            data = request(raw_url(f"{org}/{repo}", revision, path))
        except Exception as exc:
            print(f"skip font {org}/{repo}/{path}: {exc}", file=sys.stderr)
            continue
        parsed = parse_font(data, path)
        if not parsed:
            continue
        file_record, family_name, subfamily, scripts, extra = parsed
        file_record["repo"] = f"{org}/{repo}"
        file_record["ref"] = revision
        details = json.loads(extra)
        category = details["category"]
        tag = {"SANS_SERIF": "Sans", "SERIF": "Serif", "DISPLAY": "Display", "HANDWRITING": "Script/Handwritten", "MONOSPACE": "Monospace"}.get(category, "Display")
        entry = families.setdefault(family_name, {"family": family_name, "source": source["id"], "designer": details["designer"] or repo_info.get("owner", {}).get("login", ""), "categories": [category], "subsets": [], "languages": [], "scripts": [], "license": license_id, "license_file": {"path": lic_path, "size": len(license_bytes), "sha256": sha(license_bytes), "repo": f"{org}/{repo}", "ref": revision}, "repo": f"{org}/{repo}", "ref": revision, "tags": [tag], "copyright": " ".join(license_bytes.decode("utf-8", "replace").splitlines()[:3]).strip(), "reserved_names": license_names(license_bytes), "sample_script": scripts[0] if scripts else "Latn", "files": []})
        for script in scripts:
            if script not in entry["scripts"]:
                entry["scripts"].append(script)
        entry["files"].append(file_record)
    result = sorted(families.values(), key=lambda f: f["family"].casefold())
    return result, revision


def build_google_mirror_family(source: dict, slug: str) -> tuple[list[dict], str] | None:
    """Collect a League family from Google's public OFL mirror when its foundry repo has sources only."""
    revision = repo_revision("google", "fonts", "main")
    directory = f"ofl/{slug}"
    entries = github_json(f"https://api.github.com/repos/google/fonts/contents/{directory}?ref=main")
    if not isinstance(entries, list):
        return None
    license_entry = next((x for x in entries if x.get("type") == "file" and Path(x["name"]).name.lower() in {"ofl.txt", "license.txt", "license"}), None)
    if not license_entry:
        print(f"League mirror {slug}: no license file")
        return None
    license_path = f"{directory}/{license_entry['name']}"
    license_bytes = request(raw_url("google/fonts", revision, license_path))
    license_id = normalize_license(license_bytes)
    if license_id not in ALLOW:
        print(f"League mirror {slug}: unverified or non-redistributable license")
        return None
    families: dict[str, dict] = {}
    for item in entries:
        if item.get("type") != "file" or Path(item["name"]).suffix.lower() not in {".ttf", ".otf", ".ttc"}:
            continue
        path = f"{directory}/{item['name']}"
        try:
            data = request(raw_url("google/fonts", revision, path))
        except Exception as exc:
            print(f"skip League mirror font {path}: {exc}")
            continue
        parsed = parse_font(data, path)
        if not parsed:
            continue
        file_record, family_name, _subfamily, scripts, extra = parsed
        file_record["repo"] = "google/fonts"
        file_record["ref"] = revision
        details = json.loads(extra)
        category = details["category"]
        tag = {"SANS_SERIF": "Sans", "SERIF": "Serif", "DISPLAY": "Display"}.get(category, "Display")
        family = families.setdefault(family_name, {"family": family_name, "source": source["id"], "designer": details["designer"] or "The League of Moveable Type", "categories": [category], "subsets": [], "languages": [], "scripts": [], "license": license_id,
            "license_file": {"path": license_path, "size": len(license_bytes), "sha256": sha(license_bytes), "repo": "google/fonts", "ref": revision}, "repo": "google/fonts", "ref": revision, "tags": [tag],
            "copyright": " ".join(license_bytes.decode("utf-8", "replace").splitlines()[:3]).strip(), "reserved_names": license_names(license_bytes), "sample_script": scripts[0] if scripts else "Latn", "files": []})
        family["files"].append(file_record)
        family["scripts"] = sorted(set(family["scripts"]) | set(scripts))
    return sorted(families.values(), key=lambda f: f["family"].casefold()), revision


def github_foundry(source: dict) -> tuple[list[dict], list[str]]:
    repos = matching_repos(source["org"], int(source.get("repo_limit", 60)))
    families: list[dict] = []
    revisions: list[str] = []
    print(f"{source['name']}: checking {len(repos)} candidate repositories")
    for info in repos:
        built = build_repo_family(source, info)
        if built:
            rows, revision = built
            if rows:
                families.extend(rows)
                revisions.append(f"{info['name']}:{revision}")
    for slug in source.get("google_fonts_slugs", []):
        try:
            built = build_google_mirror_family(source, slug)
        except Exception as exc:
            print(f"skip Google Fonts mirror {slug}: {exc}")
            built = None
        if built:
            rows, revision = built
            families.extend(rows)
            revisions.append(f"google/fonts/{slug}:{revision}")
    return unique_families(families), revisions


def fontshare_adapter(source: dict) -> tuple[list[dict], list[str]]:
    """Index Fontshare entries marked OFL using their linked upstream repositories.

    Fontshare's API serves webfont binaries, but OFL entries include upstream GitHub project links.
    We fetch installable TTF/OTF files and license files from those repositories. ITF FFL entries
    are intentionally excluded because their license does not permit redistribution.
    """
    try:
        catalog = json_request("https://api.fontshare.com/v2/fonts")
    except Exception as exc:
        raise RuntimeError(f"Fontshare catalog unavailable: {exc}") from exc
    if isinstance(catalog, dict):
        catalog = catalog.get("fonts", catalog.get("data", []))
    rows = catalog if isinstance(catalog, list) else []
    open_families = [f for f in rows if str(f.get("license_type", f.get("license", ""))).lower() in {"sil_ofl", "ofl", "ofl-1.1"}]
    print(f"Fontshare: API reports {len(open_families)} OFL entries; FFL/proprietary entries excluded")
    families: list[dict] = []
    revisions: list[str] = []
    seen_repos: set[str] = set()
    for entry in open_families:
        story = str(entry.get("story") or "")
        match = re.search(r"https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", story)
        if not match:
            print(f"Fontshare: skip {entry.get('name', entry.get('slug', '?'))}: no explicit GitHub source")
            continue
        org, repo = match.group(1), match.group(2).removesuffix(".git")
        repo_key = f"{org}/{repo}"
        if repo_key in seen_repos:
            continue
        seen_repos.add(repo_key)
        try:
            info = github_json(f"https://api.github.com/repos/{org}/{repo}")
            built = build_repo_family(source, info)
        except Exception as exc:
            print(f"Fontshare: skip {entry.get('name', repo)} ({repo_key}): {exc}")
            continue
        if not built:
            continue
        source_families, revision = built
        wanted = str(entry.get("name", "")).casefold().strip()
        matched = [f for f in source_families if f["family"].casefold().strip() == wanted]
        if not matched:
            matched = source_families[:1] if len(source_families) == 1 else []
        if matched:
            families.extend(matched)
            revisions.append(f"{repo_key}:{revision}")
    return unique_families(families), revisions


def google_index_adapter(source: dict) -> tuple[dict, list[str]]:
    index = json.loads(request("https://raw.githubusercontent.com/aiongg/craft-font-index/main/indexes/google-fonts.json"))
    index["source_info"]["curated"] = True
    before = len(index.get("families", []))
    index["families"] = [f for f in index.get("families", [])
                          if f.get("license") in ALLOW and isinstance(f.get("license_file"), dict)]
    removed = before - len(index["families"])
    if removed:
        print(f"Google Fonts: excluded {removed} upstream records without an explicit allowed license file")
    # Publish a single stable URL per font; this is the source the validator checks.
    index["source_info"]["file_urls"] = ["https://raw.githubusercontent.com/{repo}/{ref}/{path}"]
    # Keep upstream byte-accurate file records and provenance. This is the upstream maintained
    # ArtCraft index; copying it avoids rebuilding or changing its Google Fonts hashes.
    return index, [index.get("commit", "")]


def unique_families(families: list[dict]) -> list[dict]:
    picked: dict[str, dict] = {}
    for family in families:
        key = family["family"].casefold()
        if key not in picked:
            picked[key] = family
        else:
            prior = picked[key]
            prior["files"].extend(family["files"])
    out = sorted(picked.values(), key=lambda x: x["family"].casefold())
    for row in out:
        row["scripts"] = sorted(set(row["scripts"]))
        row["files"] = sorted(row["files"], key=lambda f: f["path"].casefold())
    return out


SCRIPT_LABELS = {"Arab": "Arabic", "Beng": "Bengali", "Cyrl": "Cyrillic", "Deva": "Devanagari", "Grek": "Greek", "Hang": "Hangul", "Hani": "Han", "Hebr": "Hebrew", "Jpan": "Japanese", "Latn": "Latin", "Thai": "Thai", "Zsym": "Symbols"}


def make_index(source: dict, families: list[dict], revisions: list[str]) -> dict:
    all_scripts = sorted({script for family in families for script in family.get("scripts", [])})
    commit = hashlib.sha1("\n".join(sorted(revisions)).encode()).hexdigest()
    return {"schema": SCHEMA, "version": VERSION, "source": source["id"], "commit": commit,
            "source_info": {"id": source["id"], "name": source["name"], "homepage": source["homepage"], "curated": True,
            "file_urls": ["https://raw.githubusercontent.com/{repo}/{ref}/{path}"]},
            "languages": [], "scripts": [{"id": s, "name": SCRIPT_LABELS.get(s, s)} for s in all_scripts], "samples": {}, "families": families}


def write_index(source: dict, index: dict) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{source['id']}.json"
    payload = json.dumps(index, ensure_ascii=False, indent=2, separators=(",", ": ")).encode("utf-8") + b"\n"
    path.write_bytes(payload)
    gz = gzip.compress(payload, compresslevel=9, mtime=0)
    (OUT / f"{source['id']}.json.gz").write_bytes(gz)
    return {"source": index["source"], "name": index["source_info"]["name"], "curated": True,
            "path": f"indexes/{source['id']}.json", "size": len(payload), "sha256": sha(payload),
            "gz_path": f"indexes/{source['id']}.json.gz", "gz_size": len(gz), "gz_sha256": sha(gz),
            "commit": index["commit"], "families": len(index["families"]), "files": sum(len(f["files"]) for f in index["families"])}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", help="regenerate only this configured source")
    parser.add_argument("--offline-fixture", action="store_true", help="write one empty schema fixture; never use for deployment")
    args = parser.parse_args()
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    sources = [s for s in config["sources"] if not args.source or s["id"] == args.source]
    if args.source and not sources:
        parser.error(f"unknown source {args.source!r}")
    catalog_entries = []
    for source in sources:
        if args.offline_fixture:
            families, revisions = [], []
        elif source["kind"] == "github_org":
            families, revisions = github_foundry(source)
        elif source["kind"] == "fontshare":
            families, revisions = fontshare_adapter(source)
        elif source["kind"] == "craft_index":
            upstream, revisions = google_index_adapter(source)
            row = {"source": upstream["source"], "name": upstream["source_info"]["name"], "curated": True,
                   "path": f"indexes/{source['id']}.json", "size": 0, "sha256": "", "gz_path": f"indexes/{source['id']}.json.gz", "gz_size": 0, "gz_sha256": "", "commit": upstream["commit"], "families": len(upstream["families"]), "files": sum(len(f["files"]) for f in upstream["families"])}
            payload = json.dumps(upstream, ensure_ascii=False, indent=2).encode() + b"\n"
            (OUT / f"{source['id']}.json").write_bytes(payload)
            gz = gzip.compress(payload, compresslevel=9, mtime=0)
            (OUT / f"{source['id']}.json.gz").write_bytes(gz)
            row.update(size=len(payload), sha256=sha(payload), gz_size=len(gz), gz_sha256=sha(gz))
            catalog_entries.append(row)
            continue
        else:
            raise ValueError(f"unsupported adapter {source['kind']}")
        index = make_index(source, families, revisions)
        catalog_entries.append(write_index(source, index))
        print(f"wrote {source['id']}: {len(families)} families / {sum(len(f['files']) for f in families)} files")
    # Keep all source indexes in sources.json, even for a one-source manual run.
    if args.source:
        previous = ROOT / "sources.json"
        old_entries = {}
        if previous.exists():
            try:
                old_entries = {x["source"]: x for x in json.loads(previous.read_text())["indexes"]}
            except Exception:
                pass
        old_entries.update({x["source"]: x for x in catalog_entries})
        catalog_entries = list(old_entries.values())
    sources_doc = {"schema": SCHEMA, "version": VERSION, "indexes": sorted(catalog_entries, key=lambda x: x["source"])}
    (ROOT / "sources.json").write_text(json.dumps(sources_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.offline_fixture:
        print("WARNING: --offline-fixture is not valid production data", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
