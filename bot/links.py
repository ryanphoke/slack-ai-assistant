"""Turn a cited source into a URL people can open."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from urllib.parse import quote

log = logging.getLogger(__name__)


def github_anchor(heading: str) -> str:
    """The anchor GitHub generates for a Markdown heading: lowercase, punctuation
    dropped, spaces to hyphens ("Meals & Per Diem" -> "meals--per-diem")."""
    slug = heading.strip().lower()
    slug = re.sub(r"[^\w\- ]", "", slug)
    return slug.replace(" ", "-")


class DocLinks:
    def __init__(self, base_url: str, overrides: dict[str, str] | None = None) -> None:
        self.base_url = base_url
        self.overrides = overrides or {}

    @classmethod
    def from_settings(cls, base_url: str, links_file: str) -> DocLinks:
        overrides: dict[str, str] = {}
        path = Path(links_file)
        if path.is_file():
            try:
                overrides = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                log.warning("Ignoring %s: %s", links_file, e)
        return cls(base_url, overrides)

    def url(self, source: dict) -> str | None:
        """URL for a source dict from the backend (keys: document, page_start, section...).

        Per-document overrides are used as given (they are usually wiki pages with
        their own anchors). Generated links point at the page (PDF) or the
        heading (Markdown) the passage came from."""
        name = source.get("document") or ""
        if name in self.overrides:
            return self.overrides[name]
        if not self.base_url or not name:
            return None
        url = self.base_url.rstrip("/") + "/" + quote(name)
        if source.get("page_start") is not None:
            return f"{url}#page={source['page_start']}"
        section = (source.get("section") or "").split(" > ")[-1]
        if section and section != source.get("title"):
            return f"{url}#{github_anchor(section)}"
        return url
