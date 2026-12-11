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
    b3iq_api_url: str
    b3iq_api_key: str | None
    b3iq_model: str
    b3iq_sandbox_id: str | None
    data_dir: Path
    db_path: Path
    demo_mode: bool
    max_concurrent_runs: int

    @property
    def in_sandbox(self) -> bool:
        return self.b3iq_api_url.startswith("http://127.0.0.1") or self.b3iq_api_url.startswith(
            "http://localhost"
        )

    @property
    def auth_mode(self) -> str:
        if self.demo_mode:
            return "demo"
        if self.b3iq_api_key and self.b3iq_api_key != "in-sandbox":
            return "api-key"
        return "sandbox-grant"


def load_settings() -> Settings:
    api_url = (
        os.getenv("B3IQ_API_URL")
        or os.getenv("B3OS_API_URL")
        or "http://127.0.0.1:7700"
    ).rstrip("/")
    api_key = os.getenv("B3IQ_API_KEY") or os.getenv("B3OS_API_KEY") or None
    if api_key is not None:
        api_key = api_key.strip() or None
    model = (
        os.getenv("B3IQ_MODEL")
        or os.getenv("B3OS_MODEL")
        or "b3iq/default"
    ).strip()
    sandbox_id = (
        os.getenv("B3IQ_SANDBOX_ID")
        or os.getenv("B3OS_SANDBOX_ID")
        or None
    )
    data_dir = Path(os.getenv("DATA_DIR", "./data")).resolve()
    db_path = data_dir / "research.db"
    demo_mode = _env_bool("DEMO_MODE", default=False)
    try:
        max_runs = max(1, min(16, int(os.getenv("MAX_CONCURRENT_RUNS", "4"))))
    except ValueError:
        max_runs = 4
    return Settings(
        app_name="b3-deep-research",
        b3iq_api_url=api_url,
        b3iq_api_key=api_key,
        b3iq_model=model,
        b3iq_sandbox_id=sandbox_id,
        data_dir=data_dir,
        db_path=db_path,
        demo_mode=demo_mode,
        max_concurrent_runs=max_runs,
    )
