"""Write the Scoop manifest of a Windows build of Terrascope with this plugin.

The build is a PyInstaller --onedir folder, and its zip holds the folder's contents: terrascope.exe
and _internal/ at the root. Scoop extracts the zip into the app folder, so `bin` is the exe at the
root and no extract_dir is needed. The zip must have `bin` at its root, or the script fails.

Usage:
    python packaging/windows/make_scoop_manifest.py --version 1.0.0-247062e-brd7c0f95 \
        --zip dist/terrascope-br_1.0.0-247062e-brd7c0f95_windows_x86_64.zip \
        --url https://github.com/<owner>/terrascope-br/releases/download/<tag>/<zip name> \
        --output dist/terrascope.json

The hash is the SHA-256 of the zip, so nothing has to be edited by hand.

The release is named after the build, so the publish job puts its number in the version afterwards:

    python packaging/windows/make_scoop_manifest.py --release 0.15 --manifest dist/terrascope.json

turns "1.0.0-247062e-brd7c0f95" into "1.0.0.0.15-247062e-brd7c0f95". Scoop splits a version at "-" and
compares the dotted part number by number, so each release counts as an upgrade of the one before
(0.15 -> 0.15.1 -> 0.16), and of every build named only by its commit hashes. Those hashes alone made
Scoop take a newer build for an older one whenever its core hash sorted lower.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

HOMEPAGE = "https://github.com/fernandoaugusto21/terrascope-br"
DESCRIPTION = ("Terrascope (fernandoaugusto21/Terrascope main) with the terrascope-br plugin: "
               "a Braille terminal map with a BRASIL tab of Brazilian data layers")
BIN = "terrascope.exe"


def manifest(version: str, url: str, sha256: str, bin_name: str = BIN) -> dict:
    return {
        "version": version,
        "description": DESCRIPTION,
        "homepage": HOMEPAGE,
        "license": "MIT",
        "url": url,
        "hash": sha256,
        "bin": bin_name,
    }


def release_version(version: str, release: str) -> str:
    """The build's version with the release number after the core's: "1.0.0-abc" and "0.15" give
    "1.0.0.0.15-abc"."""
    if not re.fullmatch(r"\d+(\.\d+)+", release):
        raise ValueError(f"not a release number: {release!r}")
    core, sep, rest = version.partition("-")
    return f"{core}.{release}{sep}{rest}"


def set_release(path: Path, release: str) -> str:
    """Write the release number into the manifest's version; return the new version."""
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = release_version(data["version"], release)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data["version"]


def check_layout(zip_path: Path, bin_name: str = BIN) -> None:
    """Raise ValueError unless the zip has bin_name at its root (not inside a folder)."""
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
    if bin_name not in names:
        top = sorted({name.split("/", 1)[0] for name in names})
        raise ValueError(f"{zip_path.name}: no {bin_name} at the root of the zip "
                         f"(top level: {', '.join(top) or 'empty'})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version")
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--url")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--release", help="put this release number in the version of --manifest")
    parser.add_argument("--manifest", type=Path, help="the manifest --release rewrites")
    args = parser.parse_args(argv)
    if args.release or args.manifest:
        if not (args.release and args.manifest):
            parser.error("--release and --manifest go together")
        try:
            print(set_release(args.manifest, args.release))
        except ValueError as error:
            raise SystemExit(f"error: {error}")
        return 0
    if not (args.version and args.zip and args.url and args.output):
        parser.error("--version, --zip, --url and --output are required")
    try:
        check_layout(args.zip)
    except ValueError as error:
        raise SystemExit(f"error: {error}")
    digest = hashlib.sha256(args.zip.read_bytes()).hexdigest()
    text = json.dumps(manifest(args.version, args.url, digest), indent=2) + "\n"
    args.output.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
