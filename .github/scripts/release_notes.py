"""Print the notes of a new release: the `Changelog:` lines of the erp4us and erp4us-ui
pull requests merged between the commits two images.lock files pin.

Usage: release_notes.py OLD_LOCK NEW_LOCK  (OLD_LOCK may be an empty file)
Lines: `- GROUP: TEXT`, GROUP a backend service (from services/NAME/ paths), `backend`
for other backend changes, or `ui`. erpctl reads them from the release tag.
"""

import json
import re
import subprocess
import sys

ORG = "erp4us-org"
SOURCES = {
    "erp4us": re.compile(r"/erp4us-runtime-[a-z0-9-]+:([0-9a-f]{40})@"),
    "erp4us-ui": re.compile(r"/workspace-ui:([0-9a-f]{40})@"),
}
CHANGELOG = re.compile(r"^\s*Changelog:\s*(\S.{0,299}?)\s*$", re.MULTILINE)
SERVICE = re.compile(r"^services/([a-z0-9-]+)/")
MERGE = re.compile(r"^Merge pull request #(\d+) ")


def api(path):
    output = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    pages = json.loads(output)
    if pages and isinstance(pages[0], list):
        return [item for page in pages for item in page]
    return pages[-1] if pages else None


def commit(lock, pattern):
    found = sorted(set(pattern.findall(lock)))
    return found[0] if len(found) == 1 else None


def groups(repo, number):
    if repo == "erp4us-ui":
        return ["ui"]
    files = api(f"repos/{ORG}/{repo}/pulls/{number}/files")
    names = sorted({m.group(1) for f in files if (m := SERVICE.match(f["filename"]))})
    return names or ["backend"]


def changes(repo, old, new):
    if not old or not new or old == new:
        return []
    compared = api(f"repos/{ORG}/{repo}/compare/{old}...{new}")
    lines = []
    for entry in compared["commits"]:
        match = MERGE.match(entry["commit"]["message"])
        if not match:
            continue
        number = match.group(1)
        body = api(f"repos/{ORG}/{repo}/pulls/{number}").get("body") or ""
        for text in CHANGELOG.findall(body):
            text = " ".join(text.split())
            lines += [f"- {group}: {text}" for group in groups(repo, number)]
    return lines


def main():
    old, new = (open(path, encoding="utf-8").read() for path in sys.argv[1:3])
    lines = []
    for repo, pattern in SOURCES.items():
        lines += changes(repo, commit(old, pattern), commit(new, pattern))
    print("\n".join(dict.fromkeys(lines)))


if __name__ == "__main__":
    main()
