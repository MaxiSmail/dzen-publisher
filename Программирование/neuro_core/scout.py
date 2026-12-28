"""Broad-audience AI Scout with deep full-text article parsing and weekly rubricator for «НейроСети 2027»."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import feedparser
import requests
from bs4 import BeautifulSoup

from neuro_core.config_shared import (
    CURATED_AI_RSS_FEEDS,
    DEFAULT_FLASH_MODEL,
    WEEKLY_RUBRICS,
    get_current_year,
    get_env,
)
from neuro_core.models import ScoutItem
from neuro_core.topic_memory import TopicMemory

logger = logging.getLogger(__name__)

# Broad-audience high-value AI signals (tools ordinary specialists, managers & business actually use)
_BROAD_PRACTICAL_KEYWORDS = {
    "chatgpt",
    "claude",
    "gemini",
    "deepseek",
    "perplexity",
    "notebooklm",
    "midjourney",
    "sora",
    "kling",
    "runway",
    "canva",
    "excel",
    "sheets",
    "notion",
    "telegram",
    "voice",
    "video",
    "image",
    "search",
    "research",
    "document",
    "pdf",
    "presentation",
    "table",
    "assistant",
    "workflow",
    "prompt",
    "productivity",
    "business",
    "нейросет",
    "промпт",
    "таблиц",
    "презентац",
    "документ",
    "видео",
    "фото",
    "голос",
    "поиск",
    "бизнес",
    "работ",
    "обучен",
    "сравнен",
    "ошибк",
    "автоматизац",
    "гайд",
    "кейс",
    "помощник",
    "бесплатн",
}

# Penalize raw low-level dev jargon, corporate PR fluff, and stock/celebrity drama
_PENALTY_KEYWORDS = {
    "customer-stories",
    "customer story",
    "stock price",
    "ipo rumor",
    "celebrity",
    "billionaire",
    "lawsuit",
    "earnings call",
    "слухи",
    "акции",
    "скандал",
    "kubernetes",
    "kernel",
    "compiler",
    "cuda",
    "embedded-ipaas",
    "self-hosted",
    "tui",
    "rust",
    "golang",
    "mcp server",
    "mcp-сервер",
    "github.com",
}

# Curated high-value evergreen broad-audience topics (used when RSS has only weak/dev noise or for planned rubrics)
_EVERGREEN_RUBRIC_TOPICS: dict[str, list[dict[str, Any]]] = {
    "tool_review": [
        {
            "title": "NotebookLM на практике: как разобрать 100 страниц договоров, инструкций и PDF за 10 минут без галлюцинаций",
            "summary": "NotebookLM работает строго по загруженным вами файлам и даёт ссылки на конкретные абзацы первоисточника, что делает его удобным инструментом для менеджеров, юристов, инженеров и студентов.",
            "facts": [
                "NotebookLM принимает PDF, Google Документы, веб-страницы, аудио и ссылки на YouTube в единый блокнот.",
                "Каждый ответ сопровождается кликабельными сносками на конкретный фрагмент загруженного документа.",
                "Инструмент умеет собирать структурированные таблицы сравнений, планы, FAQ и аудиообзоры по вашим файлам.",
                "Главное ограничение — плохо распознаёт кривые сканы без текстового слоя и не заменяет финальную проверку критичных цифр человеком.",
            ],
            "keywords": ["notebooklm", "pdf", "документы", "нейросети", "работа"],
        },
        {
            "title": "Perplexity против обычного поиска: когда нейропоисковик реально экономит час работы, а когда врёт",
            "summary": "Практическая проверка нейропоиска для анализа рынка, подбора поставщиков, сверки нормативов и подготовки к переговорам.",
            "facts": [
                "Perplexity объединяет живой поиск по вебу и сводку с прямыми ссылками на каждый источник.",
                "Режим глубокого исследования (Deep Research) собирает структурированный отчёт по десяткам страниц за 2–4 минуты.",
                "Главный риск — устаревшие страницы и маркетинговые статьи в выдаче, поэтому цены, законы и ГОСТы нужно перепроверять по ссылке.",
            ],
            "keywords": ["perplexity", "поиск", "аналитика", "бизнес", "нейросети"],
        },
    ],
    "workflow_case": [
        {
            "title": "Как превратить хаотичную переписку и голосовые в чёткое ТЗ и список задач за 3 минуты",
            "summary": "Пошаговый рабочий сценарий для менеджеров, руководителей и фрилансеров: забираем сырой текст из чата или расшифровку звонка и прогоняем через структурированный промпт.",
            "facts": [
                "Самая частая потеря времени в работе — ручной разбор длинных переписок и созвонов на конкретные поручения со сроками.",
                "Если дать нейросети жёсткую схему вывода (Цель, Что делаем, Кто отвечает, Срок, Открытые вопросы), она не выдумывает лишнее и сразу подсвечивает пробелы.",
                "Перед отправкой коллегам достаточно пробежать глазами блок «Открытые вопросы» — обычно там всплывают 2–3 забытые детали.",
            ],
            "keywords": ["промпты", "задачи", "переписка", "работа", "менеджмент"],
        },
        {
            "title": "Разбор Excel-таблиц и отчётов через нейросеть: как находить ошибки, формулы и выводы без знаний программиста",
            "summary": "Практический способ очищать грязные таблицы, писать сложные формулы и готовить краткую сводку для руководителя за 5 минут.",
            "facts": [
                "Нейросети уверенно пишут формулы ВПР/XLOOKUP, СУММЕСЛИМН и сводные расчёты, если показать им точные названия столбцов и 3 строки примера.",
                "Никогда не загружайте в публичные чаты персональные данные, ИНН клиентов и коммерческую тайну — сначала замените названия на условные «Клиент А / Б».",
                "Всегда просите модель сначала объяснить логику формулы простыми словами, а затем проверить её на одном тестовом примере.",
            ],
            "keywords": ["excel", "таблицы", "отчёты", "промпты", "бизнес"],
        },
    ],
    "comparison_mistakes": [
        {
            "title": "Почему нейросеть пишет вам «водянистые» тексты: 4 ошибки в запросе, которые легко исправить за минуту",
            "summary": "Разбор реальных причин, почему ответы ChatGPT, Claude и Gemini выглядят как школьный реферат, и конкретный шаблон, который сразу меняет качество текста.",
            "facts": [
                "Ошибка 1: просьба «напиши хороший текст про X» без адресата, цели и контекста — модель вынуждена писать усреднённые банальности.",
                "Ошибка 2: отсутствие примера тона (1 абзац вашего реального текста решает 80% проблемы «роботизированного» стиля).",
                "Ошибка 3: попытка получить готовый документ за один заход вместо двух шагов: сначала тезисный план и факты, потом сам текст.",
                "Ошибка 4: отсутствие явных запретов (список стоп-слов, длина, формат вывода).",
            ],
            "keywords": ["промпты", "ошибки", "тексты", "chatgpt", "claude"],
        },
        {
            "title": "ChatGPT, Claude или Gemini для повседневной работы: честное сравнение на 4 реальных задачах",
            "summary": "Проверил три главные нейросети на одинаковых рабочих задачах: деловое письмо, разбор длинного PDF, работа с таблицей и мозговой штурм идей.",
            "facts": [
                "Claude заметно естественнее пишет живые русские тексты и реже скатывается в канцелярит при редактировании писем и статей.",
                "Gemini выигрывает, когда нужно загрузить огромный документ, презентацию или связать работу с Google Документами и Таблицами.",
                "ChatGPT остаётся самым универсальным комбайном для быстрых повседневных задач, голосового режима и анализа файлов.",
                "Нет смысла искать одну «идеальную» модель — на практике выгоднее держать связку из двух под разные типы задач.",
            ],
            "keywords": ["chatgpt", "claude", "gemini", "сравнение", "нейросети"],
        },
    ],
    "weekly_digest": [
        {
            "title": "3 рабочие привычки с нейросетями, которые реально экономят по часу каждый день",
            "summary": "Спокойная практическая подборка без погони за сотней новых сервисов: как выжать максимум из тех инструментов, что уже открыты во вкладке.",
            "facts": [
                "Привычка 1: надиктовывать черновики писем и планов голосом на 2 минуты и просить нейросеть собрать чистую структуру без слов-паразитов.",
                "Привычка 2: использовать модель как «дотошного критика» перед отправкой КП, письма или отчёта — просить найти 3 слабых места и непонятные формулировки.",
                "Привычка 3: хранить личную мини-библиотеку из 5–7 своих повторяющихся промптов вместо того, чтобы каждый раз формулировать задачу с нуля.",
            ],
            "keywords": ["подборка", "продуктивность", "промпты", "нейросети", "привычки"],
        },
    ],
}


def get_rubric_for_date(now: datetime | None = None) -> str:
    """Map weekday to a clean editorial rubric (Mon=tool_review, Wed=workflow_case, Fri=comparison_mistakes, Sun=weekly_digest)."""
    dt = now or datetime.now(timezone.utc)
    wd = dt.weekday()  # Mon=0 .. Sun=6
    if wd in (0, 1):
        return "tool_review"
    if wd in (2, 3):
        return "workflow_case"
    if wd in (4, 5):
        return "comparison_mistakes"
    return "weekly_digest"


def _clean_html_text(raw: str, max_len: int = 500) -> str:
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    if len(text) > max_len:
        return text[: max_len - 3].rstrip() + "..."
    return text


def fetch_article_full_text(url: str, *, session: Any | None = None, timeout: int = 12, max_chars: int = 4500) -> str:
    """Download and extract clean readable main text from a source URL so the editor never guesses from 2 RSS lines."""
    if not url or not url.startswith(("http://", "https://")):
        return ""
    http = session or requests.Session()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    try:
        resp = http.get(url, headers=headers, timeout=timeout)
        if resp.status_code != 200:
            return ""
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "html" not in ctype and "xml" not in ctype and "text" not in ctype:
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "iframe"]):
            tag.decompose()

        container = soup.find("article") or soup.find("main") or soup.body or soup
        paragraphs: list[str] = []
        seen: set[str] = set()
        for el in container.find_all(["h1", "h2", "h3", "p", "li"]):
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if len(txt) < 30 or txt in seen:
                continue
            seen.add(txt)
            paragraphs.append(txt)
            if sum(len(p) for p in paragraphs) >= max_chars:
                break

        full = "\n".join(paragraphs)
        if len(full) > max_chars:
            full = full[:max_chars].rsplit(" ", 1)[0].rstrip() + "…"
        return full
    except Exception as exc:
        logger.debug("Full-text fetch skipped for %s: %s", url, exc)
        return ""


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
        if any(pk in tok for pk in _BROAD_PRACTICAL_KEYWORDS) and tok not in priority:
            priority.append(tok)
    for tok in tokens:
        if tok not in priority and len(tok) >= 4:
            priority.append(tok)
        if len(priority) >= 8:
            break
    return priority[:8]


def _extract_facts(
    title: str,
    summary: str,
    source: str,
    *,
    full_text: str = "",
    extra_facts: list[str] | None = None,
) -> list[str]:
    facts: list[str] = []
    if extra_facts:
        facts.extend([f.strip() for f in extra_facts if f and f.strip()])
    corpus = full_text or summary
    if corpus:
        for block in corpus.splitlines():
            for sent in re.split(r"(?<=[.!?])\s+", block.strip()):
                sent = sent.strip()
                if 35 <= len(sent) <= 280 and sent not in facts:
                    facts.append(sent)
                if len(facts) >= 7:
                    break
            if len(facts) >= 7:
                break
    if not facts and title:
        facts.append(f"{title} (источник: {source})")
    return facts[:7]


def score_candidate(
    item: ScoutItem,
    *,
    now: datetime | None = None,
    popularity_signal: float = 0.0,
) -> float:
    """Score a candidate by broad-audience usefulness, recency, and absence of dev/PR noise."""
    ref_now = now or datetime.now(timezone.utc)
    score = 12.0

    dt = _parse_date(item.published_at)
    if dt is not None:
        age_hours = max((ref_now - dt).total_seconds() / 3600.0, 0.0)
        if age_hours <= 24:
            score += 28.0
        elif age_hours <= 72:
            score += 22.0
        elif age_hours <= 168:
            score += 12.0
        else:
            score += 2.0
    else:
        score += 8.0

    haystack = f"{item.title} {item.url} {item.summary} {' '.join(item.keywords)}".lower()
    broad_hits = sum(1 for kw in _BROAD_PRACTICAL_KEYWORDS if kw in haystack)
    score += min(broad_hits * 6.0, 36.0)

    penalty_hits = sum(1 for kw in _PENALTY_KEYWORDS if kw in haystack)
    score -= penalty_hits * 18.0

    if item.source.startswith("rss:Habr"):
        score += 5.0
    elif item.source.startswith(("rss:OpenAI", "rss:Google", "rss:The Verge")):
        score += 6.0
    elif item.source.startswith("editorial:"):
        score += 10.0

    score += min(max(popularity_signal, 0.0), 15.0)
    return round(score, 2)


class Scout:
    """Broad-audience AI Scout: curated RSS + deep full-text extraction + weekly editorial rubricator."""

    def __init__(
        self,
        topic_memory: TopicMemory | None = None,
        http_session: Any | None = None,
        timeout: int = 12,
    ) -> None:
        self.topic_memory = topic_memory or TopicMemory()
        self.session = http_session or requests.Session()
        self.timeout = timeout
        self._headers = {"User-Agent": "NeuroSeti2027-Scout/2.0 (+https://t.me/neuro_tech2026)"}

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

    def fetch_evergreen_for_rubric(self, rubric: str) -> list[ScoutItem]:
        """Return curated broad-audience editorial topics for the requested rubric."""
        raw_list = _EVERGREEN_RUBRIC_TOPICS.get(rubric) or _EVERGREEN_RUBRIC_TOPICS["workflow_case"]
        out: list[ScoutItem] = []
        for entry in raw_list:
            item = ScoutItem(
                title=entry["title"],
                url="",
                source=f"editorial:{rubric}",
                summary=entry["summary"],
                full_text="\n".join([entry["summary"], *entry["facts"]]),
                facts=list(entry["facts"]),
                keywords=list(entry["keywords"]),
                published_at=datetime.now(timezone.utc).isoformat(),
                language="ru",
                rubric=rubric,
            )
            item.score = score_candidate(item, popularity_signal=12.0)
            out.append(item)
        return out

    def fetch_gemini_grounding(
        self,
        topic_hint: str = "practical AI tools and updates for everyday work, business, documents, and creativity",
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

            year = get_current_year()
            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=25_000))
            prompt = (
                f"Найди 3 реальных свежих и полезных ИИ-обновления или инструмента {year} года "
                f"для широкой аудитории (специалисты, менеджеры, бизнес — без узкого кода и GitHub): {topic_hint}. "
                'Верни строго JSON-массив: [{"title":..., "url":..., "summary":..., "facts":[...]}].'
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

    def enrich_with_full_text(self, item: ScoutItem) -> ScoutItem:
        """Fetch full readable article text for a selected candidate and extract dense factual bullets."""
        if item.full_text and len(item.full_text) >= 500:
            return item
        if not item.url or not item.url.startswith(("http://", "https://")):
            return item
        full = fetch_article_full_text(item.url, session=self.session, timeout=self.timeout)
        if not full:
            return item
        enriched_facts = _extract_facts(item.title, item.summary, item.source, full_text=full, extra_facts=item.facts)
        return item.model_copy(update={"full_text": full, "facts": enriched_facts})

    def discover(
        self,
        *,
        limit: int = 5,
        rubric: str | None = None,
        sources_override: list[ScoutItem | dict[str, Any]] | None = None,
        enable_gemini_grounding: bool = False,
        grounding_fn: Callable[[str], list[ScoutItem]] | None = None,
        deduplicate: bool = True,
        window_days: int = 30,
        fetch_full_text: bool = True,
    ) -> list[ScoutItem]:
        """Collect, score for broad audience, deduplicate, enrich top winners with full text, and tag rubric."""
        active_rubric = rubric if rubric in WEEKLY_RUBRICS else get_rubric_for_date()
        candidates: list[ScoutItem] = []

        if sources_override is not None:
            for raw in sources_override:
                item = raw if isinstance(raw, ScoutItem) else ScoutItem.model_validate(raw)
                if item.score <= 0:
                    item.score = score_candidate(item)
                if not item.facts:
                    item.facts = _extract_facts(item.title, item.summary, item.source, full_text=item.full_text)
                if not item.keywords:
                    item.keywords = _extract_keywords(item.title, item.summary)
                candidates.append(item.model_copy(update={"rubric": item.rubric or active_rubric}))
        else:
            # For workflow_case and comparison_mistakes rubrics, blend curated evergreen scenarios with fresh RSS
            if active_rubric in ("workflow_case", "comparison_mistakes"):
                candidates.extend(self.fetch_evergreen_for_rubric(active_rubric))
            candidates.extend(self.fetch_rss())
            if enable_gemini_grounding or grounding_fn is not None:
                candidates.extend(self.fetch_gemini_grounding(grounding_fn=grounding_fn))
            # Always keep curated rubric topics as quality floor if RSS has only weak/low-scoring items
            if active_rubric not in ("workflow_case", "comparison_mistakes"):
                candidates.extend(self.fetch_evergreen_for_rubric(active_rubric))

        seen_urls: set[str] = set()
        filtered: list[ScoutItem] = []
        for cand in sorted(candidates, key=lambda c: c.score, reverse=True):
            if sources_override is None and cand.score < 22.0:
                continue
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
            tagged = cand.model_copy(update={"rubric": active_rubric})
            if fetch_full_text and sources_override is None and len(filtered) < 2:
                tagged = self.enrich_with_full_text(tagged)
            filtered.append(tagged)
            if len(filtered) >= limit:
                break

        return filtered
