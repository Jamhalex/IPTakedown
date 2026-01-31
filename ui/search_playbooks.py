"""Deterministic search playbooks for manual-only hunt suggestions."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

PLAYBOOKS: List[Dict[str, Any]] = [
    {
        "playbook_id": "music_v1",
        "version": "v1",
        "work_type_match": ["music", "audio"],
        "query_templates": [
            "\"{title}\" download",
            "\"{title}\" mp3",
            "\"{client}\" \"{title}\" mp3",
            "\"{title}\" free download",
            "\"{title}\" lyrics download",
            "\"{title}\" filetype:mp3",
        ],
        "default_targets": [
            "youtube.com",
            "soundcloud.com",
            "bandcamp.com",
            "reddit.com",
            "telegram.me",
        ],
    },
    {
        "playbook_id": "image_v1",
        "version": "v1",
        "work_type_match": ["image", "photo", "photography", "art", "graphic"],
        "query_templates": [
            "\"{filename}\"",
            "\"{title}\" \"{client}\"",
            "\"{title}\" wallpaper",
            "\"{title}\" site:pinterest.com",
            "\"{title}\" site:imgur.com",
        ],
        "default_targets": [
            "pinterest.com",
            "imgur.com",
            "reddit.com",
            "facebook.com",
            "instagram.com",
        ],
        "manual_hint": "Use Google Images/Lens: upload the original image and review matches.",
    },
    {
        "playbook_id": "software_v1",
        "version": "v1",
        "work_type_match": ["software", "app", "application", "saas"],
        "query_templates": [
            "\"{title}\" crack",
            "\"{title}\" serial key",
            "\"{title}\" keygen",
            "\"{title}\" license key",
            "\"{title}\" download crack",
            "\"{title}\" torrent",
        ],
        "default_targets": ["github.com", "reddit.com", "telegram.me"],
    },
    {
        "playbook_id": "text_v1",
        "version": "v1",
        "work_type_match": ["text", "book", "article", "pdf"],
        "query_templates": [
            "\"{title}\" pdf",
            "\"{title}\" download",
            "\"{title}\" \"{client}\"",
            "\"{title}\" filetype:pdf",
        ],
        "default_targets": ["reddit.com", "scribd.com", "archive.org"],
    },
    {
        "playbook_id": "video_v1",
        "version": "v1",
        "work_type_match": ["video", "film", "movie"],
        "query_templates": [
            "\"{title}\" streaming",
            "\"{title}\" free watch",
            "\"{title}\" download",
            "\"{title}\" filetype:mp4",
        ],
        "default_targets": ["youtube.com", "vimeo.com", "reddit.com"],
    },
]


def list_playbooks() -> List[Dict[str, Any]]:
    return [dict(item) for item in PLAYBOOKS]


def match_playbooks(work_type: str) -> List[Dict[str, Any]]:
    value = (work_type or "").strip().lower()
    if not value:
        return []
    matched = []
    for playbook in PLAYBOOKS:
        for token in playbook.get("work_type_match") or []:
            token_value = str(token).strip().lower()
            if not token_value:
                continue
            if value == token_value or token_value in value:
                matched.append(playbook)
                break
    return matched


def render_queries(playbook: Dict[str, Any], context: Dict[str, str]) -> List[str]:
    queries: List[str] = []
    templates = playbook.get("query_templates") or []
    for template in templates:
        if not _template_has_fields(template, context):
            continue
        try:
            rendered = template.format(**context)
        except KeyError:
            continue
        value = " ".join(str(rendered).split())
        if value:
            queries.append(value)
    return queries


def playbook_manual_hint(playbook: Dict[str, Any]) -> Optional[str]:
    hint = playbook.get("manual_hint")
    if hint:
        return str(hint)
    return None


def _template_has_fields(template: str, context: Dict[str, str]) -> bool:
    for key in re.findall(r"{([a-z_]+)}", template):
        if not context.get(key):
            return False
    return True
