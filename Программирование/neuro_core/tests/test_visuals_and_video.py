"""Tests for Design System Playwright rendering, Art Director, Vision Gate, FFmpeg Video, and CLI samples."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from neuro_core.art_director import ArtDirector, build_clean_flux_prompt
from neuro_core.cli_samples import generate_reference_samples
from neuro_core.design_system import render_visual_spec
from neuro_core.models import ThemeMode, VisionResult, VisualKind, VisualSpec
from neuro_core.video_engine import build_default_video_script, render_vertical_video, resolve_ffmpeg_exe
from neuro_core.vision_gate import verify_visual


def test_design_system_renders_real_cards(tmp_path: Path) -> None:
    tg_spec = VisualSpec(
        kind=VisualKind.TG_CARD,
        title="Тестовая карточка Telegram",
        subtitle="Линейный контур и чёткая кириллица",
        steps=["Шаг 1: подготовка", "Шаг 2: запуск", "Шаг 3: проверка"],
        code_snippet="SELECT id, status FROM orders LIMIT 10;",
        theme=ThemeMode.DARK,
        width=1200,
        height=675,
    )
    tg_path = render_visual_spec(tg_spec, tmp_path / "tg_card.png")
    with Image.open(tg_path) as img:
        assert img.size == (1200, 675)
    assert verify_visual(tg_path).passed

    vk_spec = VisualSpec(
        kind=VisualKind.VK_CAROUSEL,
        title="Карусель ВКонтакте",
        bullets=["Пункт 1", "Пункт 2"],
        slide_index=1,
        slide_total=3,
        theme=ThemeMode.LIGHT,
        width=1080,
        height=1080,
    )
    vk_path = render_visual_spec(vk_spec, tmp_path / "vk_slide.png")
    with Image.open(vk_path) as img:
        assert img.size == (1080, 1080)
    assert verify_visual(vk_path).passed

    dzen_cmp = VisualSpec(
        kind=VisualKind.DZEN_COMPARISON,
        title="Сравнение инструментов 2026",
        comparison_rows=[
            ["Параметр", "Подход A", "Подход B"],
            ["Скорость", "1.2 сек", "0.4 сек"],
            ["Точность", "Базовая", "Высокая"],
        ],
        width=1280,
        height=720,
    )
    dzen_path = render_visual_spec(dzen_cmp, tmp_path / "dzen_cmp.png")
    with Image.open(dzen_path) as img:
        assert img.size == (1280, 720)
    assert verify_visual(dzen_path).passed


def test_vision_gate_rejects_blank_and_undersized(tmp_path: Path) -> None:
    small = tmp_path / "tiny.png"
    small.write_bytes(b"123")
    res_small = verify_visual(small)
    assert not res_small.passed

    blank = tmp_path / "blank.png"
    Image.new("RGB", (1280, 720), color=(20, 20, 20)).save(blank)
    res_blank = verify_visual(blank)
    assert not res_blank.passed


def test_art_director_flux_prompt_and_vision_retry(tmp_path: Path, monkeypatch) -> None:
    clean = build_clean_flux_prompt("Modern office desk, Avoid: robot faces, neon glow, cyberpunk, 3d render, pollinations")
    low = clean.lower()
    assert "avoid:" not in low
    assert "robot" not in low
    assert "neon" not in low
    assert "cyberpunk" not in low
    assert "pollinations" not in low

    # Mock CF FLUX endpoint returning a valid PNG bytes payload, but Vision Gate rejects FLUX twice -> falls back to design_system
    sample_png = tmp_path / "mock_flux.png"
    # Create textured high-variance image > 10KB
    img = Image.effect_noise((1280, 720), 40).convert("RGB")
    img.save(sample_png, format="PNG")
    png_bytes = sample_png.read_bytes()

    class _FakeResp:
        headers = {"Content-Type": "image/png"}
        content = png_bytes

        def raise_for_status(self) -> None:
            return None

    captured_payloads: list[dict] = []

    class _FakeSession:
        def post(self, url: str, headers: dict, json: dict, timeout: int) -> _FakeResp:
            captured_payloads.append({"url": url, "json": json})
            return _FakeResp()

    monkeypatch.setenv("CF_ACCOUNT_ID", "acc-test")
    monkeypatch.setenv("CF_API_TOKEN", "tok-test")

    def fake_vision(path: Path, context: str) -> VisionResult:
        if "Editorial HTML cover fallback" in context:
            return VisionResult(passed=True, score=0.95, model_used="mock-vision")
        return VisionResult(passed=False, score=0.2, issues=["mock_flux_rejection"], model_used="mock-vision")

    ad = ArtDirector(http_session=_FakeSession(), vision_fn=fake_vision, max_retries=1)
    out_path, backend = ad.generate_16x9_cover(
        "Minimalist oak desk with aluminum laptop",
        tmp_path / "final_cover.png",
        title_fallback="Надёжный обход сбоев",
    )
    assert out_path.is_file()
    assert backend == "design-system-fallback"
    assert len(captured_payloads) == 2
    assert captured_payloads[0]["json"]["steps"] == 4
    assert captured_payloads[0]["json"]["width"] == 1280
    assert captured_payloads[0]["json"]["height"] == 720
    assert "pollinations" not in captured_payloads[0]["url"]


def test_video_engine_builds_valid_mp4(tmp_path: Path) -> None:
    ffmpeg_exe = resolve_ffmpeg_exe()
    assert ffmpeg_exe.is_file()

    script = build_default_video_script(
        title="Автоматизация отчётов в 2026 году",
        points=[
            "Сбор данных из CRM по расписанию",
            "Валидация JSON-схемы без ручной правки",
            "Отправка готовой сводки в Telegram",
        ],
        channel="vk",
    )
    # Use 3 slides with short durations so test runs quickly while producing real 1080x1920 MP4
    script.slides = script.slides[:3]
    for s in script.slides:
        s.duration_sec = 2.0

    mp4_path = tmp_path / "short_9x16.mp4"
    meta = render_vertical_video(script, mp4_path, offline_tts=True)
    assert mp4_path.is_file()
    assert meta["size_bytes"] > 20_000
    assert meta["audio_backend"] == "offline-wav-fallback"
    header = mp4_path.read_bytes()[:32]
    assert b"ftyp" in header


def test_cli_samples_offline_smoke(tmp_path: Path) -> None:
    manifest = generate_reference_samples(tmp_path / "samples", offline=True)
    assert Path(manifest["manifest_path"]).is_file()
    parsed = json.loads(Path(manifest["manifest_path"]).read_text(encoding="utf-8"))

    assert parsed["channels"]["dzen"]["validation_ok"] is True
    assert len(parsed["channels"]["dzen"]["visuals"]) == 3
    assert all(parsed["channels"]["dzen"]["vision_passed"])

    assert parsed["channels"]["telegram"]["validation_ok"] is True
    assert parsed["channels"]["telegram"]["caption_len"] <= 1024
    assert all(parsed["channels"]["telegram"]["vision_passed"])

    assert parsed["channels"]["vk"]["validation_ok"] is True
    assert len(parsed["channels"]["vk"]["visuals"]) == 3
    assert all(parsed["channels"]["vk"]["vision_passed"])

    assert Path(parsed["channels"]["video"]["mp4_path"]).is_file()
    assert parsed["channels"]["video"]["size_bytes"] > 20_000
