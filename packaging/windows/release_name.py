"""Name and notes of the next Windows build release: "0.<N> (<summary>)", or "0.<N>.<M> (...)"
for a hotfix.

The version follows the highest one among the names of the earlier releases ("0.<N>" or
"0.<N>.<M>"; none = 0.0). A build whose pull requests all come from hotfix branches
("hf-*") is the next patch of that version (0.9 -> 0.9.1 -> 0.9.2); any other build is the
next minor (0.9.2 -> 0.10). The pull requests are those whose merge commits are in this
build and not in the previous release's: the previous release's tag
("windows-<core>-br<plugin>-c<TerrascopeBrCore>-r<TerrascopeRmsp>" commits; the releases made
before the split have only "windows-<core>-br<plugin>") says what it was built from, and the
workflow compares that with this build in each repository. A repository the previous tag does
not name ("-") has no base: the workflow reads its recent history instead.

The summary joins the pull request titles with " + ", cut to MAX_SUMMARY characters
("rebuild" when nothing was merged). The notes are the release's changelog: each pull
request with its link and the first paragraph of its description, core first.

A milestone holds a release back (the gate): when a pull request of the build belongs to a milestone
named like a version ("0.23.1"), the release waits until no repository has an open issue or pull
request in a milestone of that name, and then takes that name as its version.

Usage (the workflow passes JSON from `gh`):
    python release_name.py previous --releases releases.json
        prints "<core> <plugin> <brcore> <rmsp>" commits of the previous release, "-" for a part
        its tag does not have (nothing when there is no previous release)
    python release_name.py pulls --messages messages.json
        prints the numbers of the pull requests merged by those commits
    python release_name.py name --releases releases.json --pulls pulls.json [--force-version 0.9.1]
        prints the name; pulls.json is a list of {"repo", "number", "title", "branch", "body", "url"};
        --force-version names it with that version instead of the next one (it must be higher
        than every earlier release's)
    python release_name.py notes --pulls pulls.json --version 0.9.1 [--install URL] [--linux-asset FILE ...]
        prints the release notes (Markdown)
    python release_name.py gate --pulls pulls.json --milestones milestones.json [--releases releases.json]
        prints {"wait": [{"title", "open"}...], "version": "0.9.1" or ""} as JSON; pulls.json entries may
        have "milestone" (its title); milestones.json is a list of {"repo", "title", "state", "open"}
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MAX_SUMMARY = 120
MAX_DESCRIPTION = 600
FALLBACK_SUMMARY = "rebuild"
HOTFIX_PREFIX = "hf-"
CORE_REPO = "fernandoaugusto21/Terrascope"
BRCORE_REPO = "fernandoaugusto21/TerrascopeBrCore"
RMSP_REPO = "fernandoaugusto21/TerrascopeRmsp"
# Changelog groups, in this order; a pull request of any other repository is the plugin's.
GROUPS = ((CORE_REPO, "Terrascope (core)"), (BRCORE_REPO, "TerrascopeBrCore (shared layers)"),
          (None, "TerrascopeBr (plugin)"), (RMSP_REPO, "TerrascopeRmsp (Greater São Paulo)"))
PARTS = ("core", "br", "brcore", "rmsp")
NUMBER = re.compile(r"^0\.(\d+)(?:\.(\d+))?(?:\s|$)")
SHA = r"([0-9a-f]{7,40})"
TAG = re.compile(rf"^windows-{SHA}-br{SHA}(?:-c{SHA}-r{SHA})?$")
MERGE = re.compile(r"^Merge pull request #(\d+) ")
MILESTONE_VERSION = re.compile(r"^0\.(\d+)(?:\.(\d+))?$")


def version_of(name: str) -> tuple[int, int] | None:
    """(N, M) of "0.<N>" (M = 0) or "0.<N>.<M>"; None for any other name."""
    match = NUMBER.match((name or "").strip())
    return (int(match.group(1)), int(match.group(2) or 0)) if match else None


def version_text(version: tuple[int, int]) -> str:
    return f"0.{version[0]}" if version[1] == 0 else f"0.{version[0]}.{version[1]}"


def next_version(names: list[str], hotfix: bool = False) -> tuple[int, int]:
    highest = max((version for name in names if (version := version_of(name)) is not None), default=(0, 0))
    return (highest[0], highest[1] + 1) if hotfix and highest != (0, 0) else (highest[0] + 1, 0)


def next_number(names: list[str]) -> int:
    """N of the next minor version (kept for callers of the first version)."""
    return next_version(names)[0]


def changes(pulls: list[dict]) -> list[dict]:
    """The pull requests that bring a change, without the ones that only move branches of one
    repository (docs/RELEASING.md, "Branches"): develop into main, a release, and main back into
    develop after a hotfix. What they carry is listed by its own pull requests."""
    return [pull for pull in pulls if not (
        pull.get("branch") in ("develop", "main") and pull.get("head_repo") == pull.get("repo"))]


def is_hotfix(pulls: list[dict]) -> bool:
    """Every pull request of the build comes from a hotfix branch (and there is one)."""
    return bool(pulls) and all(str(pull.get("branch") or "").startswith(HOTFIX_PREFIX) for pull in pulls)


def tag_commits(tag: str) -> dict[str, str | None] | None:
    """{"core", "br", "brcore", "rmsp"} commits of a build tag; brcore and rmsp are None in a tag made
    before the split ("windows-<core>-br<plugin>"). None for any other tag."""
    match = TAG.match(tag or "")
    return dict(zip(PARTS, match.groups())) if match else None


def build_tag(core: str, br: str, brcore: str, rmsp: str) -> str:
    """The tag of a build: every commit it was made from, 7 characters each."""
    return f"windows-{core[:7]}-br{br[:7]}-c{brcore[:7]}-r{rmsp[:7]}"


def previous_build(releases: list[dict]) -> dict[str, str | None] | None:
    """The commits of the release with the highest version, read from its tag."""
    numbered = [(version, release) for release in releases if (version := version_of(release.get("name"))) is not None]
    if not numbered:
        return None
    return tag_commits(max(numbered, key=lambda pair: pair[0])[1].get("tagName") or "")


def previous_commits(releases: list[dict]) -> tuple[str, str] | None:
    """(core commit, plugin commit) of the release with the highest version, read from its tag."""
    build = previous_build(releases)
    return (build["core"], build["br"]) if build else None


def merged_pulls(messages: list[str]) -> list[int]:
    """Pull request numbers of the "Merge pull request #N from ..." commits, in order."""
    numbers = []
    for message in messages:
        match = MERGE.match(message or "")
        if match and int(match.group(1)) not in numbers:
            numbers.append(int(match.group(1)))
    return numbers


def summary(titles: list[str], limit: int = MAX_SUMMARY) -> str:
    seen: list[str] = []
    for title in titles:
        title = " ".join(str(title).split())
        if title and title not in seen:
            seen.append(title)
    text = " + ".join(seen) or FALLBACK_SUMMARY
    return text if len(text) <= limit else text[: limit - 1].rstrip(" +") + "…"


def forced_version(names: list[str], text: str) -> tuple[int, int]:
    """The version asked by hand: "0.<N>" or "0.<N>.<M>", higher than every earlier release's."""
    text = text.strip()
    version = version_of(text) if re.fullmatch(r"0\.\d+(?:\.\d+)?", text) else None
    if version is None:
        raise ValueError(f"not a version like 0.13 or 0.13.1: {text!r}")
    highest = max((v for name in names if (v := version_of(name)) is not None), default=(0, 0))
    if version <= highest:
        raise ValueError(f"{text} is not higher than the latest release, {version_text(highest)}")
    return version


def release_name(names: list[str], titles: list[str], hotfix: bool = False, force: str = "") -> str:
    version = forced_version(names, force) if force else next_version(names, hotfix)
    return f"{version_text(version)} ({summary(titles)})"


def milestone_version(title: str) -> str:
    """The release version a milestone names: "0.23.1" -> "0.23.1", "0.23.0" and "0.23" -> "0.23";
    "" when its title is not a version (a milestone like "backlog" does not hold a release)."""
    match = MILESTONE_VERSION.match((title or "").strip())
    return version_text((int(match.group(1)), int(match.group(2) or 0))) if match else ""


def build_milestones(pulls: list[dict]) -> list[str]:
    """The version milestones of the build's pull requests, in order, each once."""
    titles: list[str] = []
    for pull in pulls:
        title = (pull.get("milestone") or "").strip()
        if milestone_version(title) and title not in titles:
            titles.append(title)
    return titles


def gate(pulls: list[dict], milestones: list[dict], names: list[str] | None = None) -> dict:
    """{"wait": [{"title", "open"}...], "version": str}: the milestones of the build that still have
    open items (summed over every repository with a milestone of that title), and the version to
    publish when none has: the highest of the build's milestones, "" when the build has none or when
    that version is not higher than every earlier release's (`names`; it was published already, so
    the build takes the next version as usual)."""
    titles = build_milestones(pulls)
    wait = []
    for title in titles:
        still_open = sum(int(milestone.get("open") or 0) for milestone in milestones
                         if (milestone.get("title") or "").strip() == title)
        if still_open:
            wait.append({"title": title, "open": still_open})
    versions = [version_of(milestone_version(title)) for title in titles]
    version = version_text(max(versions)) if versions and not wait else ""
    if version and names is not None:
        highest = max((v for name in names if (v := version_of(name)) is not None), default=(0, 0))
        if version_of(version) <= highest:
            version = ""
    return {"wait": wait, "version": version}


def first_paragraph(body: str, limit: int = MAX_DESCRIPTION) -> str:
    """The first paragraph of a pull request description, on one line."""
    for paragraph in re.split(r"\n\s*\n", (body or "").replace("\r\n", "\n")):
        text = " ".join(paragraph.split())
        if text:
            return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
    return ""


def notes(pulls: list[dict], version: str, install_url: str = "", linux_assets: list[str] | None = None) -> str:
    """The release's changelog (Markdown): core pull requests, then the plugin's."""
    lines = [f"## {version}: changes", ""]
    if not pulls:
        lines += ["No pull request merged since the previous release (a rebuild).", ""]
    known = {repo for repo, _ in GROUPS if repo}
    groups = [(heading, [p for p in pulls if (p.get("repo") == repo if repo else p.get("repo") not in known)])
              for repo, heading in GROUPS]
    for heading, group in groups:
        if not group:
            continue
        lines += [f"### {heading}", ""]
        for pull in group:
            title = " ".join(str(pull.get("title") or "").split())
            link = f"[#{pull.get('number')}]({pull.get('url')})" if pull.get("url") else f"#{pull.get('number')}"
            lines.append(f"- **{title}** ({link})")
            description = first_paragraph(pull.get("body") or "")
            if description:
                lines.append(f"  {description}")
        lines.append("")
    lines += ["---", "", "terrascope.exe with this plugin; the tag names the core and plugin commits it was built from"
              " (and, since the split, the TerrascopeBrCore and TerrascopeRmsp commits: -c<commit>-r<commit>)."]
    if install_url:
        lines.append(f"Install the newest build: `scoop install {install_url}`")
    if linux_assets:
        files = ", ".join(f"`{name}`" for name in linux_assets)
        lines.append(f"Linux: download {files} from this release, extract it (`tar -xzf <file>`) and run "
                     "`terrascope/terrascope`.")
    return "\n".join(lines).rstrip() + "\n"


def _read(path: Path | None, default):
    return json.loads(path.read_text(encoding="utf-8") or "null") if path else default


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("previous", "pulls", "name", "notes", "tag", "gate"))
    parser.add_argument("--commits", nargs=4, metavar=("CORE", "BR", "BRCORE", "RMSP"), help="tag: the four commits")
    parser.add_argument("--releases", type=Path)
    parser.add_argument("--pulls", type=Path, help="name / notes: JSON list of the build's pull requests")
    parser.add_argument("--titles", type=Path, help="name: JSON list of titles (first version; no hotfix detection)")
    parser.add_argument("--messages", type=Path, help="pulls: JSON list of commit messages")
    parser.add_argument("--version", help="notes: the version the notes are for")
    parser.add_argument("--force-version", default="", help="name: this version instead of the next one")
    parser.add_argument("--install", default="", help="notes: the Scoop manifest URL")
    parser.add_argument("--linux-asset", action="append", default=[], help="notes: a Linux tar.gz of the release")
    parser.add_argument("--milestones", type=Path, help="gate: JSON list of {repo, title, state, open}")
    args = parser.parse_args(argv)
    if args.action == "gate":
        names = [release.get("name") or "" for release in _read(args.releases, []) or []] if args.releases else None
        print(json.dumps(gate(_read(args.pulls, []) or [], _read(args.milestones, []) or [], names)))
        return 0
    if args.action == "pulls":
        print(" ".join(str(number) for number in merged_pulls(_read(args.messages, []) or [])))
        return 0
    if args.action == "notes":
        print(notes(changes(_read(args.pulls, []) or []), args.version or "", args.install, args.linux_asset), end="")
        return 0
    if args.action == "tag":
        print(build_tag(*args.commits))
        return 0
    releases = _read(args.releases, []) or []
    if args.action == "previous":
        build = previous_build(releases)
        if build:
            print(*(build[part] or "-" for part in PARTS))
        return 0
    pulls = changes(_read(args.pulls, []) or [])
    titles = [pull.get("title") or "" for pull in pulls] if args.pulls else (_read(args.titles, []) or [])
    try:
        name = release_name([release.get("name") or "" for release in releases], titles, is_hotfix(pulls),
                            args.force_version)
    except ValueError as error:
        print(f"release_name: {error}", file=sys.stderr)
        return 2
    print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
