"""Black-box acceptance tests for M2 (CF Worker bot catalog, prompt catalog, growth assets, hygiene)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from neuro_core.validator import check_no_closing_question, check_vk_formatting
from neuro_growth_assets.cross_article_generator import (
    SAMPLE_ARTICLE_DICT,
    build_habr_draft,
    build_vc_draft,
)

TESTS_DIR = Path(__file__).resolve().parent
PROGRAMMING_DIR = TESTS_DIR.parent
REPO_ROOT = PROGRAMMING_DIR.parent

CATALOG_DIR = PROGRAMMING_DIR / "neuro_prompts_catalog"
WORKER_DIR = PROGRAMMING_DIR / "neuro_tg_bot_worker"
GROWTH_DIR = PROGRAMMING_DIR / "neuro_growth_assets"
REAL_DZEN_SAMPLE = REPO_ROOT / ".agents" / "skills" / "dzen_publisher" / "scripts" / "archive" / "post_20261108_231257.json"

_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:\\|file:///)")


def test_prompts_catalog_matches_worker_registry_and_pack_files() -> None:
    catalog_json_path = CATALOG_DIR / "catalog.json"
    assert catalog_json_path.is_file()
    catalog_data = json.loads(catalog_json_path.read_text(encoding="utf-8"))

    # Load exported PACKS & defaults from ES module via Node.js
    node_script = (
        "import * as c from './neuro_tg_bot_worker/src/catalog.mjs'; "
        "console.log(JSON.stringify({"
        "DEFAULT_PACK_ID: c.DEFAULT_PACK_ID, "
        "DEFAULT_CATALOG_BASE_URL: c.DEFAULT_CATALOG_BASE_URL, "
        "PACKS: c.PACKS"
        "}));"
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        cwd=str(PROGRAMMING_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    worker_data = json.loads(proc.stdout)

    assert catalog_data["default_pack_id"] == worker_data["DEFAULT_PACK_ID"]
    assert catalog_data["repository"] == worker_data["DEFAULT_CATALOG_BASE_URL"]

    json_packs = {p["id"]: p for p in catalog_data["packs"]}
    worker_packs = worker_data["PACKS"]
    assert set(json_packs.keys()) == set(worker_packs.keys())
    assert len(json_packs) == 5  # bundle + 4 thematic packs

    for pack_id, jp in json_packs.items():
        wp = worker_packs[pack_id]
        assert jp["title"] == wp["title"]
        assert jp["short_label"] == wp["shortLabel"]
        assert jp["category"] == wp["category"]
        assert jp["file_path"] == wp["filePath"]
        assert jp["attachment_name"] == wp["attachmentName"]
        assert jp["summary"] == wp["summary"]

        target_md = CATALOG_DIR / jp["file_path"]
        assert target_md.is_file(), f"Missing pack markdown: {target_md}"
        content = target_md.read_text(encoding="utf-8")
        assert len(content.strip()) > 300
        assert not _ABS_PATH_RE.search(content), f"Absolute local path found in {target_md}"
        assert check_no_closing_question(content) == [], f"Closing question found in {target_md}"

    for meta_file in ("README.md", "LICENSE", "CONTRIBUTING.md"):
        p = CATALOG_DIR / meta_file
        assert p.is_file(), f"Missing catalog file: {p}"
        assert not _ABS_PATH_RE.search(p.read_text(encoding="utf-8"))


def test_cross_article_generator_converts_sample_and_real_dzen_archive(tmp_path: Path) -> None:
    payloads: list[tuple[str, dict]] = [("sample", SAMPLE_ARTICLE_DICT)]
    if REAL_DZEN_SAMPLE.is_file():
        payloads.append(("real_archive", json.loads(REAL_DZEN_SAMPLE.read_text(encoding="utf-8"))))

    for label, payload in payloads:
        vc_md = build_vc_draft(payload)
        habr_md = build_habr_draft(payload)

        for platform, md in (("vc", vc_md), ("habr", habr_md)):
            # Strip trailing metadata/links or check body before footer for closing questions
            assert "[[VISUAL_" not in md, f"Raw [[VISUAL_N]] leaked in {label}/{platform}"
            assert "[PROMPT]" not in md and "[/PROMPT]" not in md
            assert ">>>" not in md
            assert "@neuro_tech2026" in md
            assert "MaxiSmail/neuro-prompts-catalog" in md

            # Check no ALL-CAPS headings in Markdown headings
            for line in md.splitlines():
                if line.startswith("## "):
                    heading = line[3:].strip()
                    alpha = [ch for ch in heading if ch.isalpha()]
                    if len(alpha) >= 8:
                        upper_ratio = sum(1 for ch in alpha if ch.isupper()) / len(alpha)
                        assert upper_ratio < 0.7, f"ALL-CAPS heading in {label}/{platform}: {line}"

            # Body section (before '---' footer) must have no closing reader questions or comment bait
            body_part = md.split("\n---\n", 1)[0]
            assert check_no_closing_question(body_part) == [], f"Closing question in {label}/{platform}"

        assert "<cut />" in habr_md

    # Verify CLI execution against real archive JSON into tmp_path
    if REAL_DZEN_SAMPLE.is_file():
        cli_proc = subprocess.run(
            [
                sys.executable,
                str(GROWTH_DIR / "cross_article_generator.py"),
                "--input",
                str(REAL_DZEN_SAMPLE),
                "--output-dir",
                str(tmp_path),
                "--prefix",
                "archive_test",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        assert "VC" in cli_proc.stdout and "HABR" in cli_proc.stdout
        assert (tmp_path / "vc_archive_test.md").is_file()
        assert (tmp_path / "habr_archive_test.md").is_file()

    # Gate 2 regression: build_vc_draft strips trailing-emoji closing questions
    emoji_q_payload = {
        "title": "Проверка очистки хвостовых вопросов с эмодзи",
        "content": (
            "## Практический вывод\n\n"
            "Разделение парсинга и LLM-генерации снижает расходы токенов.\n\n"
            "Что думаете? 🚀"
        ),
        "tags": ["python", "ии"],
    }
    vc_clean = build_vc_draft(emoji_q_payload)
    vc_body_only = vc_clean.split("\n---\n", 1)[0]
    assert "Что думаете" not in vc_body_only
    assert check_no_closing_question(vc_body_only) == []

    # Check committed pre-generated drafts in neuro_growth_assets/drafts/
    for draft_name in ("vc_sample_article.md", "habr_sample_article.md"):
        draft_path = GROWTH_DIR / "drafts" / draft_name
        assert draft_path.is_file()
        draft_text = draft_path.read_text(encoding="utf-8")
        assert "[[VISUAL_" not in draft_text
        assert check_no_closing_question(draft_text.split("\n---\n", 1)[0]) == []


def test_mutual_pr_templates_comply_with_r5() -> None:
    templates_dir = GROWTH_DIR / "templates"
    expected = ("mutual_pr_outreach.md", "mutual_pr_tg_post.md", "mutual_pr_vk_post.md")

    for name in expected:
        tpl_path = templates_dir / name
        assert tpl_path.is_file(), f"Missing template: {tpl_path}"
        content = tpl_path.read_text(encoding="utf-8")
        assert "@neuro_tech2026" in content
        assert not _ABS_PATH_RE.search(content)

        # Validate each fenced template block individually for R5 compliance
        blocks = re.findall(r"```(?:text|html)?\n(.*?)```", content, flags=re.DOTALL)
        assert blocks, f"No fenced template blocks found in {name}"
        for idx, block in enumerate(blocks, start=1):
            assert check_no_closing_question(block) == [], f"Closing question in {name} block {idx}"
            assert ">>>" not in block
            if name == "mutual_pr_vk_post.md":
                assert check_vk_formatting(block) == [], f"VK formatting violation in {name} block {idx}"


def test_m1_and_m2_repo_hygiene_no_pollinations_secrets_or_user_paths() -> None:
    m1_m2_roots = [
        PROGRAMMING_DIR / "neuro_core",
        WORKER_DIR,
        CATALOG_DIR,
        GROWTH_DIR,
    ]
    user_path_re = re.compile(r"(?:C:\\Users\\|D:\\Яндекс|file:///)", re.IGNORECASE)
    secret_re = re.compile(r"(?:ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|vk1\.a\.[A-Za-z0-9_-]{20,})")

    for root in m1_m2_roots:
        assert root.is_dir(), f"Missing M1/M2 directory: {root}"
        for file_path in root.rglob("*"):
            if not file_path.is_file():
                continue
            if any(part in {"__pycache__", ".pytest_cache", "node_modules", ".wrangler"} for part in file_path.parts):
                continue
            assert file_path.name != ".env", f"Committed .env file found in M1/M2: {file_path}"
            if file_path.suffix.lower() not in {".py", ".mjs", ".js", ".json", ".md", ".toml", ".txt"}:
                continue

            text = file_path.read_text(encoding="utf-8", errors="replace")
            assert "pollinations.ai" not in text.lower(), f"Forbidden pollinations.ai reference in {file_path}"
            assert not secret_re.search(text), f"Potential hardcoded secret in {file_path}"
            assert not user_path_re.search(text), f"Hardcoded user path in {file_path}"
