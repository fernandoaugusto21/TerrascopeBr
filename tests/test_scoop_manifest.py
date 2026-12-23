"""The Scoop manifest of the Windows build: the zip holds the --onedir folder's contents, so the
exe is at the root of the zip and `bin` names it."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "packaging" / "windows" / "make_scoop_manifest.py"
spec = importlib.util.spec_from_file_location("make_scoop_manifest", SCRIPT)
scoop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoop)

URL = "https://github.com/fernandoaugusto21/terrascope-br/releases/download/windows-x/terrascope-br.zip"


def make_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def onedir_zip(tmp_path: Path) -> Path:
    """What the workflow makes: the folder's contents at the root, _internal/ next to the exe."""
    return make_zip(tmp_path / "terrascope-br_1.0.0_windows_x86_64.zip", {
        "terrascope.exe": b"exe",
        "_internal/base_library.zip": b"lib",
        "_internal/python313.dll": b"dll",
    })


def test_the_manifest_points_at_the_exe_at_the_root():
    data = scoop.manifest("1.0.0", URL, "ab" * 32)
    assert data == {
        "version": "1.0.0",
        "description": scoop.DESCRIPTION,
        "homepage": "https://github.com/fernandoaugusto21/terrascope-br",
        "license": "MIT",
        "url": URL,
        "hash": "ab" * 32,
        "bin": "terrascope.exe",
    }
    assert "extract_dir" not in data   # the zip has no folder to strip


def test_the_hash_is_the_sha256_of_the_zip_and_bin_is_the_exe(tmp_path):
    zip_path = onedir_zip(tmp_path)
    output = tmp_path / "terrascope-br.json"
    assert scoop.main(["--version", "1.0.0-abc", "--zip", str(zip_path), "--url", URL,
                       "--output", str(output)]) == 0
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["hash"] == hashlib.sha256(zip_path.read_bytes()).hexdigest()
    assert written["url"] == URL
    assert written["version"] == "1.0.0-abc"
    assert written["bin"] == "terrascope.exe"


def test_a_zip_with_the_exe_inside_a_folder_is_refused(tmp_path):
    # A zip of dist/ (terrascope/terrascope.exe) would need extract_dir: refuse it instead.
    zip_path = make_zip(tmp_path / "wrong.zip", {"terrascope/terrascope.exe": b"exe",
                                                 "terrascope/_internal/x.dll": b"dll"})
    output = tmp_path / "terrascope-br.json"
    with pytest.raises(SystemExit, match="no terrascope.exe at the root of the zip"):
        scoop.main(["--version", "1.0.0", "--zip", str(zip_path), "--url", URL, "--output", str(output)])
    assert not output.exists()


def test_a_zip_without_the_exe_is_refused(tmp_path):
    zip_path = make_zip(tmp_path / "empty.zip", {"_internal/x.dll": b"dll"})
    with pytest.raises(ValueError, match="top level: _internal"):
        scoop.check_layout(zip_path)


def test_the_check_follows_the_bin_name(tmp_path):
    zip_path = make_zip(tmp_path / "other.zip", {"tool.exe": b"exe"})
    scoop.check_layout(zip_path, "tool.exe")
    with pytest.raises(ValueError):
        scoop.check_layout(zip_path)   # default bin is terrascope.exe


# ---- the release number in the version ----------------------------------------------------


def test_the_release_number_goes_after_the_core_version(tmp_path):
    assert scoop.release_version("1.0.0-40e1445-br3edd68e-c3af6171-r28125d3", "0.15") == \
        "1.0.0.0.15-40e1445-br3edd68e-c3af6171-r28125d3"
    path = tmp_path / "terrascope-br.json"
    path.write_text(json.dumps(scoop.manifest("1.0.0-abc", URL, "ab" * 32)), encoding="utf-8")
    assert scoop.main(["--release", "0.15.1", "--manifest", str(path)]) == 0
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["version"] == "1.0.0.0.15.1-abc"
    assert written["url"] == URL and written["hash"] == "ab" * 32


@pytest.mark.parametrize("release", ["", "15", "0.15 (title)", "v0.15"])
def test_a_release_that_is_not_a_number_is_refused(tmp_path, release):
    with pytest.raises(ValueError):
        scoop.release_version("1.0.0-abc", release)


def _split(version: str, delimiter: str) -> list:
    """SplitVersion of Scoop's lib/versions.ps1."""
    version = re.sub(r"[a-zA-Z]+", lambda m: f"{delimiter}{m.group()}{delimiter}", version)
    return [int(part) if re.fullmatch(r"\d+", part) else part
            for part in version.split(delimiter) if part != ""]


def scoop_compare(reference: str, difference: str, delimiter: str = "-") -> int:
    """Compare-Version of Scoop's lib/versions.ps1: 1 when difference is newer than reference.
    PowerShell compares strings without case, as casefold() does here for these ASCII parts."""
    reference, difference = reference.replace("+", "-"), difference.replace("+", "-")
    if reference == difference:
        return 0
    ref, diff = _split(reference, delimiter), _split(difference, delimiter)
    for i in range(max(len(ref), len(diff))):
        if i >= len(ref):
            return -1 if re.search("alpha|beta|rc|pre", str(diff[i])) else 1
        if i >= len(diff):
            return 1 if re.search("alpha|beta|rc|pre", str(ref[i])) else -1
        a, b = ref[i], diff[i]
        for sub in (".", "_"):
            if sub in str(a) or sub in str(b):
                result = scoop_compare(str(a), str(b), sub)
                if result:
                    return result
                break
        else:
            if isinstance(a, str) or isinstance(b, str):
                a, b = str(a).casefold(), str(b).casefold()
            if b > a:
                return 1
            if b < a:
                return -1
    return 0


BUILD = "40e1445-br3edd68e-c3af6171-r28125d3"
# Versions published before the release number: Scoop saw 1.0.0-d06f214-... as older than
# 1.0.0-e01fe56-... (issue #38), and 1.0.0-40e1445-... (0.14) as older than 1.0.0-869e503-... (0.13.1).
HASH_ONLY = ["1.0.0-e01fe56-brc34f096", "1.0.0-d06f214-br3ffc91b",
             "1.0.0-869e503-br3edd68e-c3af6171-ra7697a8", "1.0.0-40e1445-br3edd68e-c3af6171-r28125d3",
             "1.0.0-fffffff-brfffffff-cfffffff-rfffffff", "1.0.0-9999999-br9999999-c9999999-r9999999"]
# Consecutive releases, each with build hashes that sort against the order.
RELEASES = ["0.15", "0.15.1", "0.15.2", "0.16", "0.17", "0.99", "0.100", "0.100.1", "0.101", "1.0"]
HASHES = ["fffffff-brfffffff", "0000000-br0000000", "9999999-br9999999", "a000000-bra000000",
          "1234567-br7654321", "e01fe56-brc34f096", "0abcdef-br0abcdef", "ffff000-brffff000",
          "1000000-br1000000", "0000001-br0000001"]
VERSIONS = [scoop.release_version(f"1.0.0-{build}", release) for release, build in zip(RELEASES, HASHES)]


def test_scoop_saw_the_hash_only_versions_out_of_order():
    assert scoop_compare("1.0.0-e01fe56-brc34f096", "1.0.0-d06f214-br3ffc91b") == -1
    assert scoop_compare("1.0.0-869e503-br3edd68e-c3af6171-ra7697a8", f"1.0.0-{BUILD}") == -1


@pytest.mark.parametrize("older,newer", list(zip(VERSIONS, VERSIONS[1:])))
def test_each_release_is_newer_than_the_one_before(older, newer):
    assert scoop_compare(older, newer) == 1
    assert scoop_compare(newer, older) == -1


@pytest.mark.parametrize("old", HASH_ONLY)
def test_the_first_numbered_release_is_newer_than_every_hash_only_version(old):
    assert scoop_compare(old, VERSIONS[0]) == 1


def _scoop_versions_ps1() -> Path | None:
    root = Path(os.environ.get("SCOOP", Path.home() / "scoop"))
    path = root / "apps" / "scoop" / "current" / "lib" / "versions.ps1"
    return path if path.is_file() and shutil.which("pwsh") else None


@pytest.mark.skipif(_scoop_versions_ps1() is None, reason="needs Scoop and pwsh")
def test_scoop_itself_agrees_with_the_port():
    pairs = list(zip(VERSIONS, VERSIONS[1:])) + [(old, VERSIONS[0]) for old in HASH_ONLY] + \
        [("1.0.0-e01fe56-brc34f096", "1.0.0-d06f214-br3ffc91b")]
    lines = "; ".join(f"Compare-Version '{a}' '{b}'" for a, b in pairs)
    script = f". '{_scoop_versions_ps1()}'; {lines}"
    out = subprocess.run(["pwsh", "-NoProfile", "-Command", script], capture_output=True, text=True,
                         check=True).stdout.split()
    assert [int(value) for value in out] == [scoop_compare(a, b) for a, b in pairs]
