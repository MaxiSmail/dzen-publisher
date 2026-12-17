"""Multi-source trend, tool, and workflow Scout for «НейроСети 2026»."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.parse import quote_plus

import feedparser
import requests
from bs4 import BeautifulSoup

from neuro_core.config_shared import CURATED_AI_RSS_FEEDS, DEFAULT_FLASH_MODEL, get_env
from neuro_core.models import ScoutItem
from neuro_core.topic_memory import TopicMemory

logger = logging.getLogger(__name__)

_PRACTICAL_KEYWORDS = {
    "github",
    "open-source",
    "opensource",
    "api",
    "sdk",
    "cli",
    "agent",
    "agents",
    "mcp",
    "rag",
    "workflow",
    "automation",
    "benchmark",
    "prompt",
    "llm",
    "local",
    "ollama",
    "python",
    "typescript",
    "docker",
    "n8n",
    "claude",
    "gemini",
    "gpt",
    "flux",
    "инструмент",
    "агент",
    "промпт",
    "автоматизац",
    "гайд",
    "кейс",
    "бенчмарк",
    "пайплайн",
}

_FLUFF_PENALTY_KEYWORDS = {
    "opinion",
    "stock price",
    "ipo rumor",
    "celebrity",
    "drama",
    "billionaire",
    "слухи",
    "акции",
    "скандал",
}


def _clean_html_text(raw: str, max_len: int = 420) -> str:
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    if len(text) > max_len:
        return text[: max_len - 3].rstrip() + "..."
    return text


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _extract_keywords(title: str, summary: str) -> list[str]:
    text = f"{title} {summary}".lower()
    tokens = re.findall(r"[a-zа-яё0-9][a-zа-яё0-9_-]{2,}", text)
    priority: list[str] = []
    for tok in tokens:
        if any(pk in tok for pk in _PRACTICAL_KEYWORDS) and tok not in priority:
            priority.append(tok)
    for tok in tokens:
        if tok not in priority and len(tok) >= 4:
            priority.append(tok)
        if len(priority) >= 8:
            break
    return priority[:8]


def _extract_facts(title: str, summary: str, source: str, extra_facts: list[str] | None = None) -> list[str]:
    facts: list[str] = []
    if extra_facts:
        facts.extend([f.strip() for f in extra_facts if f and f.strip()])
    if summary:
        for sent in re.split(r"(?<=[.!?])\s+", summary):
            sent = sent.strip()
            if len(sent) >= 24 and sent not in facts:
                facts.append(sent)
            if len(facts) >= 4:
                break
    if not facts and title:
        facts.append(f"{title} (источник: {source})")
    return facts[:5]


def score_candidate(
    item: ScoutItem,
    *,
    now: datetime | None = None,
    popularity_signal: float = 0.0,
) -> float:
    """Score a candidate by recency, practicality, and source signal."""
    ref_now = now or datetime.now(timezone.utc)
    score = 10.0

    dt = _parse_date(item.published_at)
    if dt is not None:
        age_hours = max((ref_now - dt).total_seconds() / 3600.0, 0.0)
        if age_hours <= 24:
            score += 30.0
        elif age_hours <= 72:
            score += 22.0
        elif age_hours <= 168:
            score += 12.0
        else:
            score += 2.0
    else:
        score += 8.0

    haystack = f"{item.title} {item.summary} {' '.join(item.keywords)}".lower()
    practical_hits = sum(1 for kw in _PRACTICAL_KEYWORDS if kw in haystack)
    score += min(practical_hits * 5.5, 33.0)

    fluff_hits = sum(1 for kw in _FLUFF_PENALTY_KEYWORDS if kw in haystack)
    score -= fluff_hits * 12.0

    if item.source.startswith("github"):
        score += 8.0
    elif item.source.startswith("rss:Habr"):
        score += 6.0

    score += min(max(popularity_signal, 0.0), 20.0)
    return round(score, 2)


class Scout:
    """Aggregates and scores AI/automation topics from RSS, GitHub, HN, Product Hunt, and Gemini."""

    def __init__(
        self,
        topic_memory: TopicMemory | None = None,
        http_session: Any | None = None,
        timeout: int = 12,
    ) -> None:
        self.topic_memory = topic_memory or TopicMemory()
        self.session = http_session or requests.Session()
        self.timeout = timeout
        self._headers = {"User-Agent": "NeuroSeti2026-Scout/1.0 (+https://t.me/neuro_tech2026)"}

    def fetch_rss(self, feeds: list[dict[str, str]] | None = None, limit_per_feed: int = 8) -> list[ScoutItem]:
        items: list[ScoutItem] = []
        for feed_cfg in feeds or CURATED_AI_RSS_FEEDS:
            url = feed_cfg["url"]
            name = feed_cfg.get("name", url)
            lang = feed_cfg.get("lang", "en")
            try:
                resp = self.session.get(url, headers=self._headers, timeout=self.timeout)
                resp.raise_for_status()
                parsed = feedparser.parse(resp.text)
                for entry in parsed.entries[:limit_per_feed]:
                    title = str(getattr(entry, "title", "") or "").strip()
                    link = str(getattr(entry, "link", "") or "").strip()
                    if not title or not link:
                        continue
                    summary = _clean_html_text(
                        str(getattr(entry, "summary", "") or getattr(entry, "description", "") or "")
                    )
                    pub = str(getattr(entry, "published", "") or getattr(entry, "updated", "") or "")
                    candidate = ScoutItem(
                        title=title,
                        url=link,
                        source=f"rss:{name}",
                        summary=summary,
                        facts=_extract_facts(title, summary, name),
                        keywords=_extract_keywords(title, summary),
                        published_at=pub or None,
                        language=lang,
                    )
                    candidate.score = score_candidate(candidate)
                    items.append(candidate)
            except Exception as exc:
                logger.warning("RSS fetch failed for %s: %s", url, exc)
        return items

    def fetch_github_trending(self, query: str = "ai agent mcp llm automation", limit: int = 8) -> list[ScoutItem]:
        since_date = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%d")
        q = quote_plus(f"{query} pushed:>={since_date}")
        api_url = f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc&per_page={limit}"
        items: list[ScoutItem] = []
        try:
            headers = {**self._headers, "Accept": "application/vnd.github+json"}
            gh_token = get_env("GITHUB_TOKEN")
            if gh_token:
                headers["Authorization"] = f"Bearer {gh_token}"
            resp = self.session.get(api_url, headers=headers, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            for repo in (data.get("items") or [])[:limit]:
                full_name = str(repo.get("full_name") or "").strip()
                html_url = str(repo.get("html_url") or "").strip()
                desc = str(repo.get("description") or "").strip()
                stars = int(repo.get("stargazers_count") or 0)
                lang = str(repo.get("language") or "Multi")
                topics = [str(t) for t in (repo.get("topics") or [])][:5]
                if not full_name or not html_url:
                    continue
                title = f"{full_name}: {desc[:90]}" if desc else full_name
                facts = [
                    f"Репозиторий {full_name} на GitHub ({stars} звёзд, основной язык: {lang}).",
                    desc or "Открытый инструмент для ИИ-автоматизации.",
                ]
                pop = min(stars / 250.0, 20.0)
                candidate = ScoutItem(
                    title=title,
                    url=html_url,
                    source="github",
                    summary=desc,
                    facts=facts,
                    keywords=topics or _extract_keywords(title, desc),
                    published_at=str(repo.get("pushed_at") or repo.get("updated_at") or ""),
                    language="en",
                )
                candidate.score = score_candidate(candidate, popularity_signal=pop)
                items.append(candidate)
        except Exception as exc:
            logger.warning("GitHub search fetch failed: %s", exc)
        return items

    def fetch_hacker_news(self, query: str = "AI agent LLM automation", limit: int = 8) -> list[ScoutItem]:
        api_url = f"https://hn.algolia.com/api/v1/search_by_date?query={quote_plus(query)}&tags=story&hitsPerPage={limit}"
        items: list[ScoutItem] = []
        try:
            resp = self.session.get(api_url, headers=self._headers, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            for hit in (data.get("hits") or [])[:limit]:
                title = str(hit.get("title") or "").strip()
                url = str(hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}").strip()
                points = int(hit.get("points") or 0)
                comments = int(hit.get("num_comments") or 0)
                if not title or not url:
                    continue
                summary = f"Обсуждение на Hacker News: {points} баллов, {comments} комментариев."
                candidate = ScoutItem(
                    title=title,
                    url=url,
                    source="hacker_news",
                    summary=summary,
                    facts=[f"{title} — рейтинг HN {points}, комментариев {comments}."],
                    keywords=_extract_keywords(title, summary),
                    published_at=str(hit.get("created_at") or ""),
                    language="en",
                )
                candidate.score = score_candidate(candidate, popularity_signal=min(points / 25.0, 18.0))
                items.append(candidate)
        except Exception as exc:
            logger.warning("Hacker News fetch failed: %s", exc)
        return items

    def fetch_product_hunt(self, limit: int = 8) -> list[ScoutItem]:
        ph_url = "https://www.producthunt.com/feed"
        items: list[ScoutItem] = []
        try:
            resp = self.session.get(ph_url, headers=self._headers, timeout=self.timeout)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.text)
            for entry in parsed.entries[: limit * 2]:
                title = str(getattr(entry, "title", "") or "").strip()
                link = str(getattr(entry, "link", "") or "").strip()
                summary = _clean_html_text(str(getattr(entry, "summary", "") or ""))
                haystack = f"{title} {summary}".lower()
                if not any(k in haystack for k in ("ai", "llm", "agent", "gpt", "claude", "automat", "workflow", "code")):
                    continue
                candidate = ScoutItem(
                    title=title,
                    url=link,
                    source="product_hunt",
                    summary=summary,
                    facts=_extract_facts(title, summary, "Product Hunt"),
                    keywords=_extract_keywords(title, summary),
                    published_at=str(getattr(entry, "published", "") or ""),
                    language="en",
                )
                candidate.score = score_candidate(candidate, popularity_signal=8.0)
                items.append(candidate)
                if len(items) >= limit:
                    break
        except Exception as exc:
            logger.warning("Product Hunt fetch failed: %s", exc)
        return items

    def fetch_gemini_grounding(
        self,
        topic_hint: str = "practical AI tools, agents, and automation workflows",
        grounding_fn: Callable[[str], list[ScoutItem]] | None = None,
    ) -> list[ScoutItem]:
        if grounding_fn is not None:
            out_items = grounding_fn(topic_hint)
            for item in out_items:
                if item.score <= 0:
                    item.score = score_candidate(item, popularity_signal=10.0)
                if not item.keywords:
                    item.keywords = _extract_keywords(item.title, item.summary)
            return out_items

        api_key = get_env("GEMINI_API_KEY")
        if not api_key:
            return []
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=25_000))
            prompt = (
                f"Найди 3 реальных свежих практических ИИ-инструмента или релиза 2026 года по теме: {topic_hint}. "
                "Верни строго JSON-массив объектов: [{\"title\":..., \"url\":..., \"summary\":..., \"facts\":[...]}]."
            )
            resp = client.models.generate_content(
                model=DEFAULT_FLASH_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    response_mime_type="application/json",
                ),
            )
            import json

            raw = json.loads(resp.text or "[]")
            out: list[ScoutItem] = []
            if isinstance(raw, list):
                for entry in raw:
                    if isinstance(entry, dict) and entry.get("title") and entry.get("url"):
                        c = ScoutItem(
                            title=str(entry["title"]),
                            url=str(entry["url"]),
                            source="gemini_grounding",
                            summary=str(entry.get("summary") or ""),
                            facts=[str(f) for f in (entry.get("facts") or [])],
                            keywords=_extract_keywords(str(entry["title"]), str(entry.get("summary") or "")),
                            published_at=datetime.now(timezone.utc).isoformat(),
                            language="ru",
                        )
                        c.score = score_candidate(c, popularity_signal=10.0)
                        out.append(c)
            return out
        except Exception as exc:
            logger.warning("Gemini grounding failed: %s", exc)
            return []

    def discover(
        self,
        *,
        limit: int = 5,
        sources_override: list[ScoutItem | dict[str, Any]] | None = None,
        enable_gemini_grounding: bool = False,
        grounding_fn: Callable[[str], list[ScoutItem]] | None = None,
        deduplicate: bool = True,
        window_days: int = 30,
    ) -> list[ScoutItem]:
        """Collect, score, deduplicate against TopicMemory, and return top ScoutItems."""
        candidates: list[ScoutItem] = []
        if sources_override is not None:
            for raw in sources_override:
                item = raw if isinstance(raw, ScoutItem) else ScoutItem.model_validate(raw)
                if item.score <= 0:
                    item.score = score_candidate(item)
                if not item.facts:
                    item.facts = _extract_facts(item.title, item.summary, item.source)
                if not item.keywords:
                    item.keywords = _extract_keywords(item.title, item.summary)
                candidates.append(item)
        else:
            candidates.extend(self.fetch_rss())
            candidates.extend(self.fetch_github_trending())
            candidates.extend(self.fetch_hacker_news())
            candidates.extend(self.fetch_product_hunt())
            if enable_gemini_grounding or grounding_fn is not None:
                candidates.extend(self.fetch_gemini_grounding(grounding_fn=grounding_fn))

        seen_urls: set[str] = set()
        filtered: list[ScoutItem] = []
        for cand in sorted(candidates, key=lambda c: c.score, reverse=True):
            norm_u = cand.url.strip().lower()
            if norm_u and norm_u in seen_urls:
                continue
            if deduplicate:
                is_dup, _reason = self.topic_memory.is_duplicate(
                    candidate_url=cand.url,
                    candidate_title=cand.title,
                    keywords=cand.keywords,
                    window_days=window_days,
                )
                if is_dup:
                    continue
            if norm_u:
                seen_urls.add(norm_u)
            filtered.append(cand)
            if len(filtered) >= limit:
                break

        return filtered
