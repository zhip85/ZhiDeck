#!/usr/bin/env python3
"""Preview or apply the public release links in a local website index.html."""

import argparse
import difflib
import json
import os
import stat
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

OLD_REPO = "https://github.com/zhip85/Beework"
NEW_REPO = "https://github.com/zhip85/ZhiDeck"
REPO_API = "https://api.github.com/repos/zhip85/ZhiDeck"
CLONE_REFS = f"{NEW_REPO}.git/info/refs?service=git-upload-pack"
LICENSE_RAW = "https://raw.githubusercontent.com/zhip85/ZhiDeck/main/LICENSE"

SLOTS = (
    (
        "visible quick-start commands",
        f'git clone <span class="k">{OLD_REPO}.git</span>\ncd Beework',
        f'git clone <span class="k">{NEW_REPO}.git</span>\ncd ZhiDeck',
        1,
    ),
    (
        "copied quick-start commands",
        f"'git clone {OLD_REPO}.git',\n      'cd Beework',",
        f"'git clone {NEW_REPO}.git',\n      'cd ZhiDeck',",
        1,
    ),
    (
        "license links",
        f'href="{OLD_REPO}/blob/main/LICENSE"',
        f'href="{NEW_REPO}/blob/main/LICENSE"',
        2,
    ),
)


def plan_update(source):
    line_ending = "\r\n" if "\r\n" in source else "\n"
    updated = source
    for label, old, new, expected in SLOTS:
        old = old.replace("\n", line_ending)
        new = new.replace("\n", line_ending)
        if source.count(old) + source.count(new) != expected:
            raise ValueError(f"Expected {expected} {label} occurrence(s). Check the website markup.")
        updated = updated.replace(old, new)
    if f"{OLD_REPO}.git" in updated or f"{OLD_REPO}/blob/main/LICENSE" in updated:
        raise ValueError("An outdated link remains outside the expected markup.")
    return updated


def fetch(url, limit):
    request = Request(url, headers={"User-Agent": "ZhiDeck-release-links"})
    with urlopen(request, timeout=15) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError(f"Expected a direct HTTP 200 from {url}")
        return response.headers.get_content_type(), response.read(limit)


def verify_public_repository():
    _, body = fetch(REPO_API, 64 * 1024)
    repo = json.loads(body)
    if (
        not isinstance(repo, dict)
        or repo.get("full_name") != "zhip85/ZhiDeck"
        or repo.get("visibility") != "public"
        or repo.get("private") is not False
        or repo.get("default_branch") != "main"
    ):
        raise ValueError("Expected the public zhip85/ZhiDeck repository with main as its default branch.")

    content_type, refs = fetch(CLONE_REFS, 128)
    if content_type != "application/x-git-upload-pack-advertisement" or b"# service=git-upload-pack" not in refs:
        raise ValueError("The HTTPS clone endpoint did not advertise Git refs anonymously.")

    _, license_text = fetch(LICENSE_RAW, 128)
    if not license_text.startswith(b"# ZhiDeck Open Source License\n"):
        raise ValueError("The public main branch did not return the expected ZhiDeck LICENSE.")


def replace_file(path, original, updated):
    mode = stat.S_IMODE(path.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".release-links-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(updated)
            stream.close()
            temporary.chmod(mode)
            if path.is_symlink() or path.read_bytes() != original:
                raise ValueError("The website file changed during validation. Review it and retry.")
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path, help="path to the website checkout's index.html")
    parser.add_argument("--apply", action="store_true", help="verify GitHub anonymously, then write locally")
    args = parser.parse_args()
    path = args.index

    try:
        if path.name != "index.html" or path.is_symlink() or not path.is_file():
            raise ValueError("Provide a regular website index.html file.")
        original = path.read_bytes()
        source = original.decode("utf-8")
        updated = plan_update(source)
        if args.apply:
            verify_public_repository()
        if updated == source:
            print(f"Release links are already current in {path}.")
        elif args.apply:
            replace_file(path, original, updated.encode("utf-8"))
            print(f"Updated release links in {path}.")
        else:
            diff = difflib.unified_diff(source.splitlines(), updated.splitlines(), str(path), str(path), lineterm="")
            print("\n".join(diff))
            print("Preview only. Use --apply after the repository is public.")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Release links: {exc}\n")


if __name__ == "__main__":
    main()
