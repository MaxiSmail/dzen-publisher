"""9:16 vertical short video builder (Playwright HTML frames + Edge-TTS + FFmpeg)."""

from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

from neuro_core.design_system import build_video_frame_html, render_html_to_image
from neuro_core.models import ThemeMode, VideoScript, VideoSlide

logger = logging.getLogger(__name__)

DEFAULT_EDGE_VOICE = "ru-RU-DmitryNeural"


def resolve_ffmpeg_exe() -> Path:
    """Resolve FFmpeg binary in order: IMAGEIO_FFMPEG_EXE -> PATH -> imageio_ffmpeg -> ms-playwright."""
    env_exe = os.getenv("IMAGEIO_FFMPEG_EXE")
    if env_exe and Path(env_exe).is_file():
        return Path(env_exe)

    which_exe = shutil.which("ffmpeg")
    if which_exe and Path(which_exe).is_file():
        return Path(which_exe)

    try:
        import imageio_ffmpeg

        ff_exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if ff_exe.is_file():
            return ff_exe
    except Exception:
        pass

    playwright_roots = []
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        playwright_roots.append(Path(local_app_data) / "ms-playwright")
    playwright_roots.append(Path.home() / "AppData" / "Local" / "ms-playwright")
    playwright_roots.append(Path.home() / ".cache" / "ms-playwright")

    for root in playwright_roots:
        if root.is_dir():
            candidates = sorted(root.glob("ffmpeg-*/ffmpeg*"), reverse=True)
            for cand in candidates:
                if cand.is_file() and cand.suffix in ("", ".exe"):
                    return cand

    raise FileNotFoundError("FFmpeg executable not found in env, PATH, imageio-ffmpeg, or ms-playwright cache")


def _generate_fallback_wav(output_wav: Path, duration_sec: float = 12.0, sample_rate: int = 22050) -> Path:
    """Pure-Python clean soft ambient cadence WAV fallback when offline/TTS is unavailable."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    num_frames = max(int(duration_sec * sample_rate), sample_rate)
    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        chunk = bytearray()
        for i in range(num_frames):
            t = i / sample_rate
            # Gentle modulated low-volume pulse so audio stream is valid & non-zero without harshness
            envelope = 0.5 + 0.5 * math.sin(2.0 * math.pi * 0.8 * t)
            sample = int(900 * envelope * math.sin(2.0 * math.pi * 220.0 * t))
            chunk.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(chunk))
    return output_wav


async def _edge_tts_save(text: str, output_mp3: Path, voice: str = DEFAULT_EDGE_VOICE) -> Path:
    import edge_tts

    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(text=text, voice=voice, rate="+5%")
    await communicate.save(str(output_mp3))
    return output_mp3


def synthesize_voiceover(
    text: str,
    output_path: Path | str,
    *,
    voice: str = DEFAULT_EDGE_VOICE,
    allow_offline_fallback: bool = True,
    offline: bool = False,
    fallback_duration_sec: float = 16.0,
) -> tuple[Path, str]:
    """Synthesize Russian voiceover via Edge-TTS, falling back to pure-Python WAV offline."""
    out = Path(output_path)
    if not offline:
        try:
            mp3_path = out.with_suffix(".mp3")
            asyncio.run(_edge_tts_save(text, mp3_path, voice=voice))
            if mp3_path.is_file() and mp3_path.stat().st_size > 2048:
                return mp3_path, "edge-tts"
        except Exception as exc:
            logger.warning("edge-tts failed (%s); using offline audio fallback=%s", exc, allow_offline_fallback)
            if not allow_offline_fallback:
                raise

    if not allow_offline_fallback:
        raise RuntimeError("Offline mode requested with allow_offline_fallback=False")
    wav_path = out.with_suffix(".wav")
    _generate_fallback_wav(wav_path, duration_sec=fallback_duration_sec)
    return wav_path, "offline-wav-fallback"


def probe_media_duration(ffmpeg_exe: Path, media_path: Path) -> float:
    """Measure audio/video duration via wave header or ffmpeg stderr parsing."""
    if media_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(media_path), "rb") as wf:
                return wf.getnframes() / float(wf.getframerate())
        except Exception:
            pass

    proc = subprocess.run(
        [str(ffmpeg_exe), "-i", str(media_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if match:
        h, m, s = int(match.group(1)), int(match.group(2)), float(match.group(3))
        return h * 3600 + m * 60 + s
    return 0.0


def build_default_video_script(
    title: str,
    points: list[str],
    *,
    prompt_snippet: str = "",
    channel: str = "vk",
) -> VideoScript:
    """Create a 4-slide 9:16 VideoScript strictly without closing questions."""
    clean_points = [p.strip() for p in points if p and p.strip()]
    while len(clean_points) < 3:
        clean_points.append("Автоматизация рутинных задач с проверкой результата")

    slides = [
        VideoSlide(
            index=1,
            kicker="НЕЙРОСЕТИ 2026 • РАЗБОР",
            headline=title[:72],
            body_points=clean_points[:2],
            narration=f"{title}. Разбираем практический сценарий внедрения за три шага.",
            duration_sec=4.5,
        ),
        VideoSlide(
            index=2,
            kicker="ШАГ 1–2 • ПАЙПЛАЙН",
            headline="Рабочий процесс",
            body_points=clean_points[:3],
            narration=f"Сначала настройте входные данные: {clean_points[0]}. Затем примените шаблон проверки.",
            duration_sec=5.5,
        ),
        VideoSlide(
            index=3,
            kicker="ГОТОВЫЙ ПРОМПТ",
            headline="Шаблон для запуска",
            body_points=["Скопируйте структуру и подставьте свои метрики"],
            code_snippet=prompt_snippet or "Роль: инженер автоматизации.\nЗадача: разбей процесс на 3 шага с проверкой результата.",
            narration="Готовый промпт для копирования уже перед вами. Используйте его в ежедневных задачах.",
            duration_sec=5.5,
        ),
        VideoSlide(
            index=4,
            kicker="НЕЙРОСЕТИ 2026",
            headline="Промпты и разборы",
            body_points=[
                "Проверенные инструменты 2026 года",
                "Готовые шаблоны без воды в Telegram",
            ],
            narration="Полный каталог рабочих промптов и схем ждёт вас в Telegram-канале НейроСети 2026.",
            duration_sec=4.5,
        ),
    ]
    return VideoScript(
        title=title,
        channel=channel,
        slides=slides,
        total_duration_sec=sum(s.duration_sec for s in slides),
    )


def render_vertical_video(
    script: VideoScript,
    output_mp4: Path | str,
    *,
    theme: ThemeMode = ThemeMode.DARK,
    offline_tts: bool = False,
) -> dict[str, str | float]:
    """Render 1080x1920 vertical slides, voiceover audio, and assemble H.264/AAC MP4."""
    if not script.slides:
        raise ValueError("VideoScript must contain at least 1 slide")

    ffmpeg_exe = resolve_ffmpeg_exe()
    out_mp4 = Path(output_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="neuro_video_") as tmp:
        tmp_dir = Path(tmp)
        frame_paths: list[Path] = []
        total = len(script.slides)

        for idx, slide in enumerate(script.slides, start=1):
            html_str = build_video_frame_html(
                slide,
                total_slides=total,
                channel=script.channel,
                theme=theme,
            )
            frame_file = tmp_dir / f"slide_{idx:02d}.png"
            render_html_to_image(html_str, frame_file, width=1080, height=1920)
            frame_paths.append(frame_file)

        narration_text = " ".join(s.narration.strip() for s in script.slides if s.narration.strip())
        planned_duration = sum(max(s.duration_sec, 2.0) for s in script.slides)
        audio_path, audio_backend = synthesize_voiceover(
            narration_text,
            tmp_dir / "voiceover",
            offline=offline_tts,
            fallback_duration_sec=planned_duration,
        )
        audio_duration = probe_media_duration(ffmpeg_exe, audio_path)
        total_dur = max(audio_duration, planned_duration, 6.0)
        weight_sum = sum(max(s.duration_sec, 1.0) for s in script.slides)
        durations = [total_dur * (max(s.duration_sec, 1.0) / weight_sum) for s in script.slides]

        concat_file = tmp_dir / "frames.txt"
        concat_lines: list[str] = []
        for frame_file, dur in zip(frame_paths, durations):
            escaped = frame_file.as_posix().replace("'", r"'\''")
            concat_lines.append(f"file '{escaped}'")
            concat_lines.append(f"duration {dur:.3f}")
        # FFmpeg concat demuxer requires repeating the last image
        last_escaped = frame_paths[-1].as_posix().replace("'", r"'\''")
        concat_lines.append(f"file '{last_escaped}'")
        concat_file.write_text("\n".join(concat_lines), encoding="utf-8")

        cmd = [
            str(ffmpeg_exe),
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-i",
            str(audio_path),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "30",
            "-vf",
            "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(out_mp4),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0 or not out_mp4.is_file():
            raise RuntimeError(f"FFmpeg failed ({proc.returncode}): {proc.stderr[-800:]}")

    size_bytes = out_mp4.stat().st_size
    if size_bytes < 10_000:
        raise RuntimeError(f"Generated MP4 is unexpectedly small ({size_bytes} bytes)")

    final_duration = probe_media_duration(ffmpeg_exe, out_mp4)
    return {
        "mp4_path": str(out_mp4),
        "size_bytes": size_bytes,
        "duration_sec": round(final_duration or total_dur, 2),
        "audio_backend": audio_backend,
        "ffmpeg_exe": str(ffmpeg_exe),
    }
