"""Print one version's section of CHANGELOG.md: release_notes.py v3.7.0

Wrapped lines are joined, because a release page shows every line break."""
import re
import sys
from pathlib import Path


def notes(changelog, version):
    parts = re.split(r"^## \[(.+?)\].*$", changelog, flags=re.M)
    body = dict(zip(parts[1::2], parts[2::2])).get(version, "").strip()
    return re.sub(r"(?<=\S)\n +(?=\S)|(?<=\S)\n(?=[^\s#\-|`])", " ", body)


if __name__ == "__main__":
    text = (Path(__file__).resolve().parent.parent / "CHANGELOG.md").read_text()
    out = notes(text, sys.argv[1].removeprefix("v"))
    if not out:
        sys.exit(f"CHANGELOG.md has no section for {sys.argv[1]}")
    print(out)
