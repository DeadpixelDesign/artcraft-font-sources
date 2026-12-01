#!/usr/bin/env python3
"""Validate published schema 1.2 indexes, attribution, hashes and upstream HTTP endpoints."""
from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ALLOW = {"OFL", "APACHE2", "UFL"}


def fail(message: str) -> None:
    raise ValueError(message)


def safe_path(value: str) -> bool:
    return bool(value) and not value.startswith("/") and all(x not in {"", ".", ".."} for x in value.split("/"))


def filled_url(template: str, path: str, family: dict, file: dict, index: dict) -> str:
    repo = file.get("repo", family.get("repo", index.get("repo", "")))
    ref = file.get("ref", family.get("ref", index.get("ref", "")))
    encoded = "/".join(urllib.parse.quote(x, safe="-._~") for x in path.split("/"))
    url = template.replace("{path}", encoded).replace("{repo}", repo).replace("{ref}", ref)
    if "{" in url or not url.startswith("https://"):
        fail(f"invalid/unfilled URL template: {url}")
    return url


def http_status(url: str) -> tuple[str, int, str]:
    if not url.startswith("https://"):
        return url, 0, "non-HTTPS URL"
    req = urllib.request.Request(url, headers={"User-Agent": "DeadpixelDesign-font-index-validator/1.0"}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=35) as response:
            return url, response.status, ""
    except urllib.error.HTTPError as exc:
        return url, exc.code, str(exc)
    except Exception as exc:
        return url, 0, str(exc)


def validate_index(index: dict, path: Path) -> list[str]:
    for key in ("schema", "version", "source", "commit", "source_info", "languages", "scripts", "families"):
        if key not in index:
            fail(f"{path}: missing top-level {key}")
    if index["schema"] != 1 or not re.fullmatch(r"1\.\d+", index["version"]):
        fail(f"{path}: unsupported schema/version {index['schema']}/{index['version']}")
    if not re.fullmatch(r"[0-9a-f]{40}", index["commit"]):
        fail(f"{path}: commit must be 40 lowercase hexadecimal characters")
    info = index["source_info"]
    if info.get("id") != index["source"] or not info.get("name") or not info.get("homepage", "").startswith("https://"):
        fail(f"{path}: invalid source_info")
    templates = info.get("file_urls", [])
    if not templates:
        fail(f"{path}: source_info.file_urls is empty")
    family_names = set()
    urls = []
    for family in index["families"]:
        for key in ("family", "source", "designer", "categories", "subsets", "languages", "scripts", "license", "files"):
            if key not in family:
                fail(f"{path}: family missing {key}: {family.get('family')}")
        if family["source"] != index["source"]:
            fail(f"{path}: {family['family']}: family source doesn't match index source")
        if family["license"] not in ALLOW:
            fail(f"{path}: {family['family']}: non-redistributable or unknown license {family['license']}")
        key = family["family"].casefold()
        if key in family_names:
            fail(f"{path}: duplicate family name {family['family']}")
        family_names.add(key)
        license_file = family.get("license_file")
        if not isinstance(license_file, dict):
            fail(f"{path}: {family['family']}: missing verified license_file")
        for field in ("path", "size", "sha256"):
            if field not in license_file:
                fail(f"{path}: {family['family']}: license_file missing {field}")
        if not safe_path(license_file["path"]) or not re.fullmatch(r"[0-9a-f]{64}", license_file["sha256"]):
            fail(f"{path}: {family['family']}: invalid license path/hash")
        license_urls = [filled_url(t, license_file["path"], family, license_file, index) for t in templates]
        urls.extend(license_urls)
        for font in family["files"]:
            for field in ("path", "size", "sha256", "style", "weight", "axes", "postscript"):
                if field not in font:
                    fail(f"{path}: {family['family']}: file missing {field}")
            if not safe_path(font["path"]) or font["size"] <= 0 or not re.fullmatch(r"[0-9a-f]{64}", font["sha256"]):
                fail(f"{path}: {family['family']}: invalid font path/size/hash")
            urls.extend(filled_url(t, font["path"], family, font, index) for t in templates)
    return sorted(set(urls))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-urls", action="store_true", help="HEAD-check every indexed font and license URL")
    parser.add_argument("--published-base", help="also verify the published Pages catalog and indexes")
    args = parser.parse_args()
    source_path = ROOT / "sources.json"
    sources_doc = json.loads(source_path.read_text(encoding="utf-8"))
    if sources_doc.get("schema") != 1 or sources_doc.get("version") != "1.2":
        fail("sources.json must use schema 1, version 1.2")
    remote_urls = []
    indexes = sources_doc.get("indexes")
    if not indexes:
        fail("sources.json has no indexes")
    seen_sources = set()
    for entry in indexes:
        for field in ("source", "name", "path", "size", "sha256", "gz_path", "gz_size", "gz_sha256", "commit", "families", "files"):
            if field not in entry:
                fail(f"sources.json index entry missing {field}")
        if entry["source"] in seen_sources:
            fail(f"sources.json repeats source {entry['source']}")
        seen_sources.add(entry["source"])
        index_path = ROOT / entry["path"]
        raw = index_path.read_bytes()
        if len(raw) != entry["size"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            fail(f"{entry['path']}: sources.json size or SHA-256 mismatch")
        gz_path = ROOT / entry["gz_path"]
        gz = gz_path.read_bytes()
        if len(gz) != entry["gz_size"] or hashlib.sha256(gz).hexdigest() != entry["gz_sha256"]:
            fail(f"{entry['gz_path']}: sources.json size or SHA-256 mismatch")
        if gzip.decompress(gz) != raw:
            fail(f"{entry['gz_path']}: gzip bytes don't match JSON")
        index = json.loads(raw)
        if index.get("source") != entry["source"] or index.get("commit") != entry["commit"]:
            fail(f"{entry['path']}: sources.json source/commit mismatch")
        if len(index.get("families", [])) != entry["families"] or sum(len(f.get("files", [])) for f in index.get("families", [])) != entry["files"]:
            fail(f"{entry['path']}: sources.json family/file count mismatch")
        urls = validate_index(index, index_path)
        remote_urls.extend(urls)
        print(f"PASS {entry['path']}: schema 1.2, {entry['families']} families, {entry['files']} files")
    if args.check_urls or args.published_base:
        pending = sorted(set(remote_urls))
        if args.published_base:
            base = args.published_base.rstrip("/")
            pending.extend([base + "/sources.json"])
            pending.extend(base + "/" + x["path"] for x in indexes)
            pending.extend(base + "/" + x["gz_path"] for x in indexes)
            pending = sorted(set(pending))
        errors = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
            futures = [pool.submit(http_status, url) for url in pending]
            for future in concurrent.futures.as_completed(futures):
                url, status, detail = future.result()
                if status != 200:
                    errors.append((url, status, detail))
        if errors:
            for url, status, detail in errors[:100]:
                print(f"FAIL HTTP {status} {url} {detail}", file=sys.stderr)
            fail(f"{len(errors)} of {len(pending)} unique upstream URLs did not return HTTP 200")
        print(f"PASS HTTP 200: all {len(pending)} unique upstream font and license URLs")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"VALIDATION ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
