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


def is_ancestor(earlier, later):
    """True for strict ancestry; operational Git errors are fatal."""
    if earlier == later:
        return False
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", earlier, later],
        check=False,
    )
    if result.returncode == 1:
        return False
    result.check_returncode()
    return True


def eligible_latest(tag, tags, head):
    """Latest is the greatest calendar tag at an eligible commit tip."""
    target_key = tag_key(tag)
    candidates = [
        (key, git("rev-parse", f"{other}^{{commit}}"))
        for other in tags
        if (key := tag_key(other)) and other != tag
    ]
    heads = {candidate_head for _, candidate_head in candidates} | {head}
    # A delayed commit must not replace a tagged descendant as Latest.
    if any(is_ancestor(head, candidate_head) for candidate_head in heads):
        return False
    # Exclude ancestry-rejected backfills from the competing versions;
    # otherwise a later-dated ancestor could prevent a descendant retry
    # that previously created its tag but failed to create its release.
    return not any(
        key > target_key and not any(is_ancestor(candidate_head, tip) for tip in heads)
        for key, candidate_head in candidates
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args()
    if not args.dry_run:
        git("fetch", "origin", "--tags", "--no-recurse-submodules")
    head = git("rev-parse", "HEAD")
    head_tags = git("tag", "--points-at", head).splitlines()
    tags = git("tag", "--list").splitlines()
    if not any(tag_key(tag) for tag in head_tags) and any(
        is_ancestor(head, git("rev-parse", f"{tag}^{{commit}}"))
        for tag in tags
        if tag_key(tag)
    ):
        # Do not allocate a misleading higher version for a delayed,
        # previously untagged commit once its descendant has a CalVer tag.
        tag = ""
    else:
        tag = choose_tag(tags, head_tags, datetime.now(timezone.utc).date())
    if not args.dry_run and tag and tag not in head_tags:
        # A competing publisher cannot replace an existing tag: this is non-force.
        git("push", "origin", f"{head}:refs/tags/{tag}")
    if args.github_output:
        if not args.dry_run:
            # Refresh remote tags after any non-force publication.
            git("fetch", "origin", "--tags", "--no-recurse-submodules")
        latest = bool(tag) and eligible_latest(
            tag, git("tag", "--list").splitlines(), head
        )
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write(f"tag={tag}\nlatest={str(latest).lower()}\n")
    else:
        print(tag)


if __name__ == "__main__":
    main()
