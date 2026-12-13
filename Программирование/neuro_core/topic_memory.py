"""Persistent cross-channel topic, URL, and semantic deduplication memory."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from neuro_core.config_shared import DEFAULT_TOPIC_MEMORY_PATH
from neuro_core.models import TopicRecord

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_referrer",
    "fbclid",
    "yclid",
    "gclid",
    "ref",
}

_STOPWORDS = {
    "и",
    "в",
    "во",
    "на",
    "с",
    "со",
    "по",
    "для",
    "как",
    "что",
    "это",
    "или",
    "от",
    "до",
    "из",
    "к",
    "у",
    "о",
    "об",
    "про",
    "без",
    "под",
    "при",
    "через",
    "год",
    "года",
    "году",
    "2026",
    "the",
    "a",
    "an",
    "and",
    "or",
    "for",
    "to",
    "in",
    "of",
    "on",
    "with",
    "how",
    "is",
    "are",
}


def normalize_url(url: str) -> str:
    """Normalize URL by removing tracking query parameters, fragment, and trailing slash."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    filtered_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith("utm_")
    ]
    clean_path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            clean_path,
            "",
            urlencode(sorted(filtered_qs)),
            "",
        )
    )


def normalize_title(title: str) -> str:
    """Lowercase title and strip punctuation/extra whitespace."""
    cleaned = re.sub(r"[^\w\sа-яА-ЯёЁ-]", " ", (title or "").lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def tokenize_title(title: str) -> set[str]:
    """Extract informative tokens from a title."""
    norm = normalize_title(title)
    tokens = [t for t in norm.split() if len(t) > 2 and t not in _STOPWORDS]
    return set(tokens)


def compute_topic_key(title: str, keywords: Iterable[str] | None = None) -> str:
    """Build deterministic topic key from normalized title tokens and keywords."""
    tokens = sorted(tokenize_title(title))
    kw_tokens = sorted(
        {
            re.sub(r"[^\wа-яА-ЯёЁ-]", "", kw.lower().strip())
            for kw in (keywords or [])
            if kw and len(kw.strip()) > 2
        }
    )
    combined = tokens[:5] + [k for k in kw_tokens if k not in tokens][:3]
    if not combined:
        norm = normalize_title(title) or "empty-topic"
        return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]
    return "-".join(combined[:6])


def _parse_iso_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return datetime.now(timezone.utc)


class TopicMemory:
    """Cross-channel topic, URL, and title deduplication store backed by JSON."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path: Path = Path(path) if path else DEFAULT_TOPIC_MEMORY_PATH
        self.records: list[TopicRecord] = []
        self.load()

    def load(self) -> list[TopicRecord]:
        if not self.path.exists():
            self.records = []
            return self.records
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.records = []
            return self.records

        loaded: list[TopicRecord] = []
        if isinstance(raw, list):
            for idx, item in enumerate(raw):
                if isinstance(item, dict):
                    try:
                        loaded.append(TopicRecord.model_validate(item))
                    except Exception:
                        title = str(item.get("title") or item.get("url") or f"record-{idx}")
                        url = str(item.get("url") or "")
                        loaded.append(
                            TopicRecord(
                                id=str(item.get("id") or f"legacy-{idx}"),
                                url=url,
                                title=title,
                                topic_key=str(item.get("topic_key") or compute_topic_key(title)),
                                keywords=list(item.get("keywords") or []),
                                channel=str(item.get("channel") or "shared"),
                                published_at=str(item.get("published_at") or datetime.now(timezone.utc).isoformat()),
                            )
                        )
                elif isinstance(item, str):
                    loaded.append(
                        TopicRecord(
                            id=hashlib.sha1(item.encode("utf-8")).hexdigest()[:12],
                            url=item,
                            title=item,
                            topic_key=compute_topic_key(item),
                            channel="legacy",
                        )
                    )
        self.records = loaded
        return self.records

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [rec.model_dump(mode="json") for rec in self.records]
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.path

    def record(
        self,
        title: str,
        url: str = "",
        keywords: Iterable[str] | None = None,
        channel: str = "shared",
        topic_key: str | None = None,
        published_at: str | None = None,
        save: bool = True,
    ) -> TopicRecord:
        """Append a newly published/selected topic into memory."""
        clean_keywords = [str(k).strip().lower() for k in (keywords or []) if str(k).strip()]
        t_key = topic_key or compute_topic_key(title, clean_keywords)
        seed = f"{channel}|{normalize_url(url)}|{normalize_title(title)}|{published_at or ''}"
        rec_id = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
        entry = TopicRecord(
            id=rec_id,
            url=url.strip(),
            title=title.strip(),
            topic_key=t_key,
            keywords=clean_keywords,
            channel=channel,
            published_at=published_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        )
        self.records.append(entry)
        if save:
            self.save()
        return entry

    def is_duplicate(
        self,
        candidate_url: str = "",
        candidate_title: str = "",
        keywords: Iterable[str] | None = None,
        window_days: int = 30,
        now: datetime | None = None,
        exclude_channels: Iterable[str] | None = None,
    ) -> tuple[bool, str]:
        """Check whether candidate URL, title, or topic_key duplicates recent memory."""
        ref_now = now or datetime.now(timezone.utc)
        cutoff = ref_now - timedelta(days=max(window_days, 0))
        norm_candidate_url = normalize_url(candidate_url)
        norm_candidate_title = normalize_title(candidate_title)
        candidate_tokens = tokenize_title(candidate_title)
        candidate_key = compute_topic_key(candidate_title, keywords) if candidate_title else ""
        excluded = {str(c).strip().lower() for c in (exclude_channels or []) if str(c).strip()}

        for rec in self.records:
            if excluded and (rec.channel or "").strip().lower() in excluded:
                continue

            rec_url = normalize_url(rec.url)
            if norm_candidate_url and rec_url and norm_candidate_url == rec_url:
                return True, f"exact_url_match:{rec.id}"

            rec_dt = _parse_iso_datetime(rec.published_at)
            if rec_dt < cutoff:
                continue

            if candidate_key and rec.topic_key and candidate_key == rec.topic_key:
                return True, f"topic_key_match:{rec.topic_key}"

            rec_title_norm = normalize_title(rec.title)
            if norm_candidate_title and rec_title_norm:
                seq_ratio = SequenceMatcher(None, norm_candidate_title, rec_title_norm).ratio()
                if seq_ratio >= 0.72:
                    return True, f"title_sequence_similarity:{seq_ratio:.2f}"

                rec_tokens = tokenize_title(rec.title)
                if candidate_tokens and rec_tokens:
                    union = candidate_tokens | rec_tokens
                    jaccard = len(candidate_tokens & rec_tokens) / len(union)
                    if jaccard >= 0.55:
                        return True, f"title_jaccard_similarity:{jaccard:.2f}"

        return False, ""

    def ingest_legacy_posted_history(self, history_path: Path | str, channel: str = "legacy") -> int:
        """Import legacy posted_history.json (list of URLs or dicts) without duplicates."""
        path = Path(history_path)
        if not path.is_file():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        if not isinstance(data, list):
            return 0

        existing_urls = {normalize_url(r.url) for r in self.records if r.url}
        added = 0
        for item in data:
            if isinstance(item, str):
                norm_u = normalize_url(item)
                if norm_u and norm_u not in existing_urls:
                    self.record(title=item, url=item, channel=channel, save=False)
                    existing_urls.add(norm_u)
                    added += 1
            elif isinstance(item, dict):
                url = str(item.get("url") or "")
                title = str(item.get("title") or url)
                norm_u = normalize_url(url)
                if (norm_u and norm_u in existing_urls) or not title:
                    continue
                self.record(
                    title=title,
                    url=url,
                    keywords=item.get("keywords") or item.get("tags") or [],
                    channel=str(item.get("channel") or channel),
                    published_at=item.get("published_at"),
                    save=False,
                )
                if norm_u:
                    existing_urls.add(norm_u)
                added += 1
        if added:
            self.save()
        return added

    def ingest_dzen_archive(self, archive_dir: Path | str) -> int:
        """Import Dzen archive/*.json files into topic memory."""
        directory = Path(archive_dir)
        if not directory.is_dir():
            return 0

        existing_ids = {r.id for r in self.records}
        existing_titles = {normalize_title(r.title) for r in self.records if r.title}
        added = 0
        for json_file in sorted(directory.glob("post_*.json")):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            article = data.get("article") if isinstance(data, dict) else None
            if not isinstance(article, dict):
                continue
            title = str(article.get("title") or "").strip()
            if not title or normalize_title(title) in existing_titles:
                continue
            tags = [str(t) for t in (article.get("tags") or [])]
            ts_raw = str(data.get("timestamp") or "")
            published_at: str | None = None
            if re.fullmatch(r"\d{8}_\d{6}", ts_raw):
                dt = datetime.strptime(ts_raw, "%Y%m%d_%H%M%S").replace(tzinfo=timezone.utc)
                published_at = dt.isoformat()
            rec_id = f"dzen-{ts_raw or json_file.stem}"
            if rec_id in existing_ids:
                continue
            self.record(
                title=title,
                url="",
                keywords=tags,
                channel="dzen",
                published_at=published_at,
                save=False,
            )
            existing_ids.add(rec_id)
            existing_titles.add(normalize_title(title))
            added += 1
        if added:
            self.save()
        return added

    def recent_titles(
        self,
        limit: int = 20,
        channel: str | None = None,
        exclude_channels: Iterable[str] | None = None,
    ) -> list[str]:
        """Return most recent titles for Critic/Scout context."""
        items = self.records
        if channel:
            items = [r for r in items if r.channel == channel]
        if exclude_channels:
            excluded = {str(c).strip().lower() for c in exclude_channels if str(c).strip()}
            items = [r for r in items if (r.channel or "").strip().lower() not in excluded]
        sorted_items = sorted(items, key=lambda r: _parse_iso_datetime(r.published_at), reverse=True)
        return [r.title for r in sorted_items[:limit]]
