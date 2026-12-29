"""Resolve and publish a UTC calendar tag, preserving all existing tags."""

import argparse
import re
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

CALVER = re.compile(r"v(\d{4})\.(\d{2})\.(\d{2})(?:\.([1-9]\d*))?$")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def tag_key(tag):
    match = CALVER.fullmatch(tag)
    if not match:
        return None
    try:
        day = date(*(int(part) for part in match.groups()[:3]))
    except ValueError:
        return None
    sequence = int(match[4] or "1")
    if match[4] and sequence < 2:
        return None
    return day, sequence


def choose_tag(tags, head_tags, day):
    existing = [(key, tag) for tag in head_tags if (key := tag_key(tag))]
    if existing:
        return max(existing)[1]
    sequence = (
        max(
            (key[1] for tag in tags if (key := tag_key(tag)) and key[0] == day),
            default=0,
        )
        + 1
    )
    base = f"v{day:%Y.%m.%d}"
    return base if sequence == 1 else f"{base}.{sequence}"


def eligible_latest(tag, tags, head):
    """A backfill must never replace a newer calendar release as Latest."""
    target_key = tag_key(tag)
    for other in tags:
        key = tag_key(other)
        if not key or other == tag:
            continue
        if key > target_key:
            return False
        # If the delayed commit predates another tagged release, it is a
        # backfill even if publication happens on a later calendar day.
        other_head = git("rev-parse", f"{other}^{{commit}}")
        if other_head == head:
            continue
        ancestor = subprocess.run(
            ["git", "merge-base", "--is-ancestor", head, other_head],
            check=False,
        )
        if ancestor.returncode == 0:
            return False
        if ancestor.returncode != 1:
            ancestor.check_returncode()
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args()
    if not args.dry_run:
        git("fetch", "origin", "--tags", "--no-recurse-submodules")
    head = git("rev-parse", "HEAD")
    head_tags = git("tag", "--points-at", head).splitlines()
    tag = choose_tag(
        git("tag", "--list").splitlines(),
        head_tags,
        datetime.now(timezone.utc).date(),
    )
    if not args.dry_run and tag not in head_tags:
        # A competing publisher cannot replace an existing tag: this is non-force.
        git("push", "origin", f"{head}:refs/tags/{tag}")
    if args.github_output:
        if not args.dry_run:
            # Refresh remote tags after any non-force publication.
            git("fetch", "origin", "--tags", "--no-recurse-submodules")
        latest = eligible_latest(tag, git("tag", "--list").splitlines(), head)
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write(f"tag={tag}\nlatest={str(latest).lower()}\n")
    else:
        print(tag)


if __name__ == "__main__":
    main()
