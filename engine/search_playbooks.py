"""Automated search playbooks for advisory-only hunter runs."""

from __future__ import annotations

import re
from typing import Any, Dict, List


PLAYBOOKS: Dict[str, List[str]] = {
    "music": [
        "\"{title}\" \"{artist}\" mp3",
        "\"{title}\" download",
        "\"{artist}\" \"{title}\" leak",
        "\"{title}\" \"{artist}\" filetype:mp3",
    ],
    "image": [
        "\"{title}\" \"{client}\"",
        "\"{title}\" wallpaper",
        "\"{title}\" \"{client}\" filetype:jpg",
    ],
    "software": [
        "\"{title}\" crack",
        "\"{title}\" serial key",
        "\"{title}\" keygen",
        "\"{title}\" license key",
    ],
    "text": [
        "\"{title}\" pdf",
        "\"{title}\" download",
        "\"{title}\" \"{client}\"",
    ],
}


def build_queries(work: Dict[str, Any], client: Any, max_queries: int) -> List[str]:
    work_type = _normalize_work_type(str(work.get("type") or work.get("work_type") or ""))
    templates = PLAYBOOKS.get(work_type, [])
    if not templates:
        return []
    context = _build_context(work, client)
    queries: List[str] = []
    seen = set()
    for template in templates:
        if len(queries) >= max_queries:
            break
        if not _template_has_fields(template, context):
            continue
        try:
            rendered = template.format(**context)
        except KeyError:
            continue
        value = " ".join(str(rendered).split())
        if not value:
            continue
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        queries.append(value)
    return queries


def _normalize_work_type(value: str) -> str:
    lowered = (value or "").strip().lower()
    if not lowered:
        return ""
    if lowered in {"audio", "song", "track"}:
        return "music"
    if lowered in {"photo", "art", "graphic", "image"}:
        return "image"
    if lowered in {"software", "app", "application", "saas"}:
        return "software"
    if lowered in {"text", "book", "article", "pdf"}:
        return "text"
    return lowered


def _build_context(work: Dict[str, Any], client: Any) -> Dict[str, str]:
    title = str(work.get("title") or "").strip()
    artist = (
        str(work.get("artist") or "")
        or str(work.get("creator") or "")
        or str(work.get("author") or "")
    )
    client_name = ""
    if isinstance(client, dict):
        client_name = str(client.get("name") or "")
    else:
        client_name = str(client or "")
    return {
        "title": title,
        "artist": artist.strip(),
        "client": client_name.strip(),
    }


def _template_has_fields(template: str, context: Dict[str, str]) -> bool:
    for key in re.findall(r"{([a-z_]+)}", template):
        if not context.get(key):
            return False
    return True
