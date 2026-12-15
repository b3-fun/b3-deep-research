from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str
    b3iq_model: str
    b3iq_sandbox_id: str | None
    data_dir: Path
    db_path: Path
    demo_mode: bool
    max_concurrent_runs: int
    publish_enabled: bool = False
    publish_routine: str | None = None
    slack_channel: str | None = None
    public_url: str | None = None


def load_settings() -> Settings:
    model = (
        os.getenv("B3IQ_MODEL")
        or os.getenv("B3OS_MODEL")
        or "b3os/default"
    ).strip()
    sandbox_id = (
        os.getenv("B3IQ_SANDBOX_ID")
        or os.getenv("B3OS_SANDBOX_ID")
        or None
    )
    data_dir = Path(os.getenv("DATA_DIR", "./data")).resolve()
    db_path = data_dir / "research.db"
    demo_mode = _env_bool("DEMO_MODE", default=False)
    publish_enabled = _env_bool("B3IQ_PUBLISH", default=_env_bool("B3OS_PUBLISH", default=False))
    publish_routine = (
        os.getenv("B3IQ_PUBLISH_ROUTINE")
        or os.getenv("B3OS_PUBLISH_ROUTINE")
        or ("publish-report" if publish_enabled else None)
    )
    slack_channel = (os.getenv("SLACK_CHANNEL") or "").strip() or None
    public_url = (os.getenv("B3IQ_PUBLIC_URL") or "").strip().rstrip("/") or None
    try:
        max_runs = max(1, min(16, int(os.getenv("MAX_CONCURRENT_RUNS", "4"))))
    except ValueError:
        max_runs = 4
    return Settings(
        app_name="b3-deep-research",
        b3iq_model=model,
        b3iq_sandbox_id=sandbox_id,
        data_dir=data_dir,
        db_path=db_path,
        demo_mode=demo_mode,
        max_concurrent_runs=max_runs,
        publish_enabled=publish_enabled,
        publish_routine=publish_routine,
        slack_channel=slack_channel,
        public_url=public_url,
    )
