"""Render the tagged changelog entry for GitHub Releases."""

from pathlib import Path
import re
import sys


def render(changelog, tag):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:[-+][\w.-]+)?", tag):
        raise ValueError(f"Invalid release tag {tag!r}")
    sections = re.split(r"^##[ \t]+", changelog, flags=re.MULTILINE)
    entries = []
    for section in sections[1:]:
        heading, _, body = section.partition("\n")
        if heading.strip() == tag:
            entries.append(body.strip())
    if len(entries) != 1:
        raise ValueError(f"Expected exactly one '## {tag}' heading in CHANGELOG.md")
    if not re.search(r"^- [ \t]*\S", entries[0], re.MULTILINE):
        raise ValueError(f"Add at least one '- ' change under '## {tag}' in CHANGELOG.md")
    return (
        entries[0] + "\n\n**Install** the attached "
        f"`qconsolidate3-{tag[1:]}.zip` via Plugins → Manage and Install Plugins → Install from ZIP.\n"
    )


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
    sys.stdout.write(render(path.read_text(encoding="utf-8"), sys.argv[1]))
