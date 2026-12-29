#!/usr/bin/env python3
"""Regenerate the auto-managed sections of the profile README.

Sections are delimited by HTML comment markers:
    <!--START_SECTION:name--> ... <!--END_SECTION:name-->

Usage:
    GITHUB_TOKEN=... python scripts/update_readme.py [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
TALKS = ROOT / "talks.yml"

USER = "CandiedCode"
EXCLUDED_OWNERS = {"candiedcode", "protopia-ai"}


# --------------------------------------------------------------------------- #
# Section replacement
# --------------------------------------------------------------------------- #
def replace_section(readme: str, name: str, body: str) -> str:
    start, end = f"<!--START_SECTION:{name}-->", f"<!--END_SECTION:{name}-->"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    if not pattern.search(readme):
        raise SystemExit(f"README is missing markers for section '{name}'")
    return pattern.sub(lambda _: f"{start}\n{body.strip()}\n{end}", readme)


# --------------------------------------------------------------------------- #
# Talks
# --------------------------------------------------------------------------- #
def _link(label: str, url: str | None) -> str:
    return f"[{label}]({url})" if url else ""


def render_talks(path: Path = TALKS) -> str:
    talks = (yaml.safe_load(path.read_text()) or []) if path.exists() else []
    if not talks:
        return "<!-- No talks yet: add entries to talks.yml -->"

    talks = sorted(talks, key=lambda t: str(t["date"]), reverse=True)
    rows = [
        "## 🎤 Talks",
        "",
        "| Date | Talk | Event | Resources |",
        "| ---- | ---- | ----- | --------- |",
    ]
    for t in talks:
        date = dt.date.fromisoformat(str(t["date"])).strftime("%b %Y")
        event = t.get("event", "")
        if t.get("event_url"):
            event = f"[{event}]({t['event_url']})"
        if t.get("location"):
            event += f" · {t['location']}"
        resources = " · ".join(
            x
            for x in (
                _link("📝 Abstract", t.get("abstract")),
                _link("📑 Slides", t.get("slides")),
                _link("🎥 Video", t.get("video")),
                _link("💻 Code", t.get("code")),
            )
            if x
        )
        rows.append(f"| {date} | **{t['title']}** | {event} | {resources} |")
    return "\n".join(rows)


# --------------------------------------------------------------------------- #
# Open source contributions
# --------------------------------------------------------------------------- #
def _gh(url: str, token: str | None) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_merged_prs(token: str | None) -> list[dict]:
    excludes = " ".join(f"-user:{o}" for o in sorted(EXCLUDED_OWNERS))
    q = f"author:{USER} type:pr is:merged is:public {excludes}"
    items, page = [], 1
    while True:
        params = urllib.parse.urlencode({"q": q, "per_page": 100, "page": page})
        data = _gh(f"https://api.github.com/search/issues?{params}", token)
        items += data["items"]
        if len(data["items"]) < 100 or len(items) >= data["total_count"] or page >= 10:
            return items
        page += 1


def render_oss(token: str | None) -> str:
    by_repo: dict[str, int] = defaultdict(int)
    for pr in fetch_merged_prs(token):
        repo = pr["repository_url"].removeprefix("https://api.github.com/repos/")
        if repo.split("/")[0].lower() not in EXCLUDED_OWNERS:
            by_repo[repo] += 1

    repos = []
    for name in by_repo:
        meta = _gh(f"https://api.github.com/repos/{name}", token)
        repos.append((meta["stargazers_count"], meta["full_name"]))
    repos.sort(key=lambda r: (-r[0], r[1].lower()))

    badges = []
    for _, full_name in repos:
        owner, repo = full_name.split("/")
        label = urllib.parse.quote(full_name, safe="/")
        badge = (
            f"https://img.shields.io/github/stars/{owner}/{repo}"
            f"?style=flat-square&logo=github&label={label}&color=2ea44f"
        )
        prs = (
            f"https://github.com/{owner}/{repo}/pulls?q="
            + urllib.parse.quote(f"is:pr author:{USER} is:merged")
        )
        badges.append(f'  <a href="{prs}"><img src="{badge}" alt="{full_name}" /></a>')

    search = urllib.parse.quote(f"author:{USER} is:pr is:merged is:public")
    return "\n".join(
        [
            "## 🌱 Open Source Contributions",
            "",
            "Upstream projects I've contributed to (merged PRs), ordered by stars:",
            "",
            "<p>",
            *badges,
            "</p>",
            "",
            f"<sub>Auto-updated weekly · [all merged PRs](https://github.com/search?q={search}"
            "&type=pullrequests)</sub>",
        ]
    )


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="print instead of writing")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    readme = README.read_text()
    updated = replace_section(readme, "talks", render_talks())
    updated = replace_section(updated, "oss", render_oss(token))

    if args.dry_run:
        print(updated)
    elif updated != readme:
        README.write_text(updated)
        print("README.md updated")
    else:
        print("README.md already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
