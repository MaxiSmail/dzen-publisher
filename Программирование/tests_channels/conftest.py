from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType

import pytest

from neuro_core.models import VisionResult

REPO_ROOT = Path(__file__).resolve().parents[2]
PROGRAMMING_DIR = REPO_ROOT / "Программирование"
DZEN_SCRIPTS = REPO_ROOT / ".agents" / "skills" / "dzen_publisher" / "scripts"
TG_SCRIPTS = PROGRAMMING_DIR / "Проект Автопостинг Telegram" / "scripts"
VK_SCRIPTS = PROGRAMMING_DIR / "Проект Автопостинг VK" / "scripts"

_CHANNEL_MODULE_NAMES = (
    "config",
    "agent_brain",
    "brain",
    "image_generator",
    "image_gen",
    "publisher",
    "analytics",
    "parser",
    "main",
    "weekly_report",
    "post_lead_magnet",
    "video_clips_generator",
    "telegram_notifier",
)


class ChannelContext:
    """Isolated importer so Dzen, TG, and VK scripts (sharing names like config.py) do not collide."""

    def __init__(self, scripts_dir: Path) -> None:
        self.scripts_dir = scripts_dir
        self._saved_sys_path: list[str] = []
        self._saved_modules: dict[str, ModuleType] = {}

    def __enter__(self) -> "ChannelContext":
        self._saved_sys_path = list(sys.path)
        for name in _CHANNEL_MODULE_NAMES:
            mod = sys.modules.pop(name, None)
            if mod is not None:
                self._saved_modules[name] = mod

        for d in (str(DZEN_SCRIPTS), str(TG_SCRIPTS), str(VK_SCRIPTS)):
            while d in sys.path:
                sys.path.remove(d)
        if str(PROGRAMMING_DIR) not in sys.path:
            sys.path.insert(0, str(PROGRAMMING_DIR))
        sys.path.insert(0, str(self.scripts_dir))
        importlib.invalidate_caches()
        return self

    def import_mod(self, name: str) -> ModuleType:
        return importlib.import_module(name)

    def __exit__(self, exc_type, exc, tb) -> None:
        for name in _CHANNEL_MODULE_NAMES:
            sys.modules.pop(name, None)
        sys.modules.update(self._saved_modules)
        sys.path[:] = self._saved_sys_path


@pytest.fixture(autouse=True)
def _mock_live_gemini_vision_in_channel_unit_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep Pillow structural QA active while preventing live Gemini Vision network hangs in mocked channel tests."""
    import neuro_core.vision_gate as vg

    monkeypatch.setattr(
        vg,
        "_default_gemini_vision",
        lambda path, ctx: VisionResult(passed=True, score=0.95, issues=[], model_used="mock-vision-qa"),
    )
