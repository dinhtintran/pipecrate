"""Every connector form opens its guide section, and every "How to get this" link on a field
points at a heading of docs/guide (the Setup guide panel shows nothing otherwise)."""

import re
from pathlib import Path

from pipecrate.channels import registry as channels
from pipecrate.destinations import registry as destinations
from pipecrate.sources import registry as sources

GUIDE = Path(__file__).resolve().parents[2] / "docs" / "guide"


def anchors() -> set[str]:
    found: set[str] = set()
    for page in sorted(GUIDE.glob("*.md")):
        fenced = False
        for line in page.read_text().splitlines():
            if line.lstrip().startswith("```"):
                fenced = not fenced
            match = not fenced and re.match(r"^#{2,4} (.+)$", line)
            if not match:
                continue
            title = match[1]
            named = re.search(r"\{#([a-z0-9-]+)\}\s*$", title)
            if named:
                found.add(named[1])
            else:
                found.add(re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", title.lower()).strip()))
    return found


def kinds():
    yield "source", list(sources().values())
    yield "destination", list(destinations().values())
    yield "channel", list(channels().values())


def test_every_connector_and_field_link_has_a_guide_heading():
    known = anchors()
    for prefix, items in kinds():
        for kind in items:
            assert f"{prefix}-{kind.id}" in known, f"docs/guide has no {{#{prefix}-{kind.id}}}"
            for field in kind.fields:
                assert not field.doc or field.doc in known, (kind.id, field.name, field.doc)
    for anchor in ("connections", "google-key", "entra-app", "sheets-share", "ga4-property",
                   "ga4-share", "reaching-servers-from-pipecrate", "troubleshooting"):
        assert anchor in known, anchor


def test_guide_links_point_at_headings():
    known = anchors()
    for page in GUIDE.glob("*.md"):
        for anchor in re.findall(r"\]\(#([\w-]+)\)", page.read_text()):
            assert anchor in known, f"{page.name}: #{anchor}"

