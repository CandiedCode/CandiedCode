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
MAX_REPOS = 12
PRS_PER_REPO = 3

# Higher = more interesting to show. Keyed by conventional-commit type.
TYPE_WEIGHT = {"feat": 5, "fix": 4, "perf": 4, "refactor": 3, "test": 2, "docs": 2}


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


def _clean_title(title: str) -> str:
    title = re.sub(r":[a-z0-9_+-]+:\s*", "", title)  # gitmoji shortcodes
    title = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]\s*", "", title)  # emoji
    title = title.replace("|", "\\|").replace("[", "(").replace("]", ")")
    return " ".join(title.split())


def _score(title: str) -> int:
    m = re.match(r"\s*(\w+)", title.lower())
    return TYPE_WEIGHT.get(m.group(1), 1) if m else 1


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
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for pr in fetch_merged_prs(token):
        repo = pr["repository_url"].removeprefix("https://api.github.com/repos/")
        if repo.split("/")[0].lower() in EXCLUDED_OWNERS:
            continue
        by_repo[repo].append(pr)

    repos = []
    for name, prs in by_repo.items():
        meta = _gh(f"https://api.github.com/repos/{name}", token)
        repos.append((meta["stargazers_count"], meta["full_name"], meta["html_url"], prs))
    repos.sort(key=lambda r: (-r[0], r[1].lower()))

    total_prs = sum(len(prs) for prs in by_repo.values())
    lines = [
        "## 🌱 Open Source Contributions",
        "",
        f"**{total_prs} merged pull requests** across **{len(repos)} upstream projects**"
        " — the most-starred are shown below.",
        "",
    ]
    for stars, full_name, url, prs in repos[:MAX_REPOS]:
        top = sorted(prs, key=lambda p: (_score(p["title"]), p["closed_at"]), reverse=True)
        picks = ", ".join(
            f"[{_clean_title(p['title'])}]({p['html_url']})" for p in top[:PRS_PER_REPO]
        )
        more = f" (+{len(prs) - PRS_PER_REPO} more)" if len(prs) > PRS_PER_REPO else ""
        lines.append(f"- **[{full_name}]({url})** ⭐ {_fmt_stars(stars)} — {picks}{more}")

    lines += [
        "",
        f"<sub>Auto-updated weekly · [all merged PRs](https://github.com/search?q="
        f"{urllib.parse.quote(f'author:{USER} is:pr is:merged is:public')}&type=pullrequests)</sub>",
    ]
    return "\n".join(lines)


def _fmt_stars(n: int) -> str:
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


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
