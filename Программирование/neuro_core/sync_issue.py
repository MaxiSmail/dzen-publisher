"""Synchronized cross-platform issue handoff store (Dzen -> Telegram -> VK)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from neuro_core.config_shared import DZEN_URL, SYNC_ISSUE_PATH
from neuro_core.models import SyncIssue


def load_latest_issue(path: Path | str | None = None) -> SyncIssue | None:
    """Load the latest synchronized issue from disk if present and valid."""
    target = Path(path) if path else SYNC_ISSUE_PATH
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return SyncIssue.model_validate(data)
    except Exception:
        return None
    return None


def save_latest_issue(issue: SyncIssue, path: Path | str | None = None) -> Path:
    """Persist synchronized issue to JSON."""
    target = Path(path) if path else SYNC_ISSUE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(issue.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target


def create_sync_issue_from_dzen(
    article_data: dict[str, Any],
    *,
    dzen_url: str = "",
    rubric: str = "tool_review",
    path: Path | str | None = None,
) -> SyncIssue:
    """Create and persist a new synchronized issue right after Dzen publication."""
    resolved_dzen_url = (dzen_url or "").strip() or DZEN_URL
    content = str(article_data.get("content") or "").strip()
    summary = " ".join(
        ln.strip()
        for ln in content.splitlines()
        if ln.strip() and not ln.strip().startswith(("## ", "[[VISUAL_", "[PROMPT]", "[/PROMPT]"))
    )[:600]

    issue = SyncIssue(
        issue_id=f"issue-{uuid.uuid4().hex[:10]}",
        rubric=str(article_data.get("rubric") or rubric or "tool_review"),
        title=str(article_data.get("title") or "").strip(),
        dzen_url=resolved_dzen_url,
        source_url=str(article_data.get("source_url") or "").strip(),
        summary=summary,
        content=content,
        ready_prompt=str(article_data.get("ready_prompt") or "").strip(),
        takeaways=[str(x).strip() for x in (article_data.get("takeaways") or []) if str(x).strip()][:5],
        tags=[str(t).strip() for t in (article_data.get("tags") or []) if str(t).strip()][:8],
        keywords=[str(k).strip() for k in (article_data.get("keywords") or []) if str(k).strip()][:10],
        image_prompt=str(article_data.get("image_prompt") or "").strip(),
        telegram_published=False,
        vk_published=False,
    )
    save_latest_issue(issue, path=path)
    return issue


def mark_issue_published(channel: str, path: Path | str | None = None) -> SyncIssue | None:
    """Mark latest synchronized issue as published for telegram or vk."""
    issue = load_latest_issue(path=path)
    if issue is None:
        return None
    if channel == "telegram":
        issue = issue.model_copy(update={"telegram_published": True})
    elif channel == "vk":
        issue = issue.model_copy(update={"vk_published": True})
    save_latest_issue(issue, path=path)
    return issue
