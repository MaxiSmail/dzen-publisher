from __future__ import annotations

from pathlib import Path

import yaml

from tests_channels.conftest import DZEN_SCRIPTS, REPO_ROOT, TG_SCRIPTS, VK_SCRIPTS


def test_no_desktop_conflict_files_remain():
    for root in (
        REPO_ROOT / ".agents" / "skills" / "dzen_publisher",
        TG_SCRIPTS.parent,
        VK_SCRIPTS.parent,
    ):
        conflicts = [
            p
            for p in root.rglob("*DESKTOP-HNDCMMI*")
            if ".chrome_profile" not in p.parts and ".venv" not in p.parts
        ]
        assert conflicts == [], f"Found conflict files: {conflicts}"


def test_zero_pollinations_and_avoid_in_channel_scripts():
    files_to_scan = [
        *DZEN_SCRIPTS.glob("*.py"),
        *TG_SCRIPTS.glob("*.py"),
        *VK_SCRIPTS.glob("*.py"),
        DZEN_SCRIPTS.parent / "SKILL.md",
        TG_SCRIPTS / ".env.example",
        VK_SCRIPTS / ".env.example",
    ]
    for fpath in files_to_scan:
        if not fpath.is_file():
            continue
        text = fpath.read_text(encoding="utf-8")
        low = text.lower()
        assert "pollinations" not in low, f"Forbidden pollinations reference in {fpath}"
        assert "avoid:" not in low, f"Forbidden negative 'Avoid:' prompt clause in {fpath}"
        assert "c:/users/maksi" not in low and "c:\\users\\maksi" not in low, (
            f"Hardcoded Windows user path found in {fpath}"
        )


def test_github_workflows_valid_and_compliant():
    wf_dir = REPO_ROOT / ".github" / "workflows"
    expected_crons = {
        "dzen_publisher.yml": ["0 9 * * 1,3,5,0"],
        "telegram_autopilot.yml": ["30 10 * * 1,3,5,0", "0 9 * * 2", "0 10 * * 4"],
        "vk_publisher.yml": ["30 11 * * 1,3,5,0"],
        "telegram_weekly_analytics.yml": ["0 6 * * 1"],
    }

    for filename, expected_list in expected_crons.items():
        wf_path = wf_dir / filename
        assert wf_path.is_file(), f"Missing workflow {wf_path}"
        raw = wf_path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw)
        # PyYAML parses bare `on:` as boolean True
        on_section = data.get("on") or data.get(True)
        assert on_section is not None
        schedules = on_section.get("schedule", [])
        crons = [s.get("cron") for s in schedules]
        assert crons == expected_list, f"{filename} cron mismatch: {crons}"

        job = next(iter(data["jobs"].values()))
        assert job.get("permissions", {}).get("contents") == "write"

    vk_raw = (wf_dir / "vk_publisher.yml").read_text(encoding="utf-8")
    assert "CURRENT_HOUR" not in vk_raw
    assert "VK_USER_TOKEN" in vk_raw
    assert "TELEGRAM_ADMIN_CHAT_ID" in vk_raw
    assert "TELEGRAM_LEAD_BOT_USERNAME" in vk_raw
    assert "playwright install --with-deps chromium" in vk_raw
    assert "latest_issue.json" in vk_raw

    tg_raw = (wf_dir / "telegram_autopilot.yml").read_text(encoding="utf-8")
    assert "playwright install --with-deps chromium" in tg_raw
    assert 'TELEGRAM_CHANNEL_ID: "@neuro_tech2026"' in tg_raw
    assert "goodies_history.json" in tg_raw
    assert "latest_issue.json" in tg_raw
    assert "topic_memory.json" in tg_raw

    dzen_raw = (wf_dir / "dzen_publisher.yml").read_text(encoding="utf-8")
    assert "TELEGRAM_LEAD_BOT_USERNAME" in dzen_raw
    assert "latest_issue.json" in dzen_raw
    assert "topic_memory.json" in dzen_raw
    assert "archive/*.json" in dzen_raw

    for wf_name in ("dzen_publisher.yml", "telegram_autopilot.yml", "vk_publisher.yml"):
        raw = (wf_dir / wf_name).read_text(encoding="utf-8")
        assert "git-auto-commit-action" not in raw, f"{wf_name} still uses git-auto-commit-action"
        assert "git diff --cached --quiet" in raw
        assert 'git add "' in raw
        assert "shopt -s nullglob" in raw
        assert "git pull --rebase" in raw

    setup_path = wf_dir / "telegram_bot_webhook_setup.yml"
    assert setup_path.is_file()
    setup_raw = setup_path.read_text(encoding="utf-8")
    setup_data = yaml.safe_load(setup_raw)
    setup_on = setup_data.get("on") or setup_data.get(True)
    assert "workflow_dispatch" in setup_on
    assert "https://neuro-tech2026-bot.maksimeryshev609.workers.dev/health" in setup_raw
    assert "https://neuro-tech2026-bot.maksimeryshev609.workers.dev/webhook" in setup_raw
    assert "setWebhook" in setup_raw
    assert "getWebhookInfo" in setup_raw
    assert "getChatMember" in setup_raw
    assert "getMe" in setup_raw
    assert "TELEGRAM_BOT_TOKEN" in setup_raw
    assert "BOT_WEBHOOK_SECRET" in setup_raw
    assert "print(token" not in setup_raw and "print(webhook_secret" not in setup_raw


def test_empty_lead_bot_username_falls_back_cleanly(monkeypatch):
    import importlib
    from tests_channels.conftest import ChannelContext

    monkeypatch.setenv("TELEGRAM_LEAD_BOT_USERNAME", "")
    for scripts_dir in (TG_SCRIPTS, VK_SCRIPTS, DZEN_SCRIPTS):
        with ChannelContext(scripts_dir) as ctx:
            cfg = importlib.reload(ctx.import_mod("config"))
            assert cfg.BOT_USERNAME == "OtchetDzenBot"
            if hasattr(cfg, "LEAD_BOT_URL"):
                assert cfg.LEAD_BOT_URL == "https://t.me/neuro_tech2026"
            if hasattr(cfg, "TELEGRAM_LEAD_BOT_URL"):
                assert cfg.TELEGRAM_LEAD_BOT_URL == "https://t.me/OtchetDzenBot?start=prompts2026"
