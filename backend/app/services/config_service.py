from sqlalchemy.orm import Session
from app.config import get_settings
from app.models import SystemConfig

DEFAULT_PLATFORM_SETTINGS = {
    "enabled_languages": ["python", "cpp", "c", "java", "javascript"],
    "default_time_limit_ms": 2000,
    "max_time_limit_ms": 15000,
    "default_memory_limit_mb": 256,
    "max_memory_limit_mb": 1024,
    "ai_judge_enabled": True,
    "rate_limit_runs_per_min": 20,
    "rate_limit_submits_per_min": 6,
}


def get_platform_settings(db: Session) -> dict:
    row = db.get(SystemConfig, "platform_settings")
    merged = dict(DEFAULT_PLATFORM_SETTINGS)
    merged["ai_judge_enabled"] = get_settings().AI_JUDGE_ENABLED
    if row and isinstance(row.value_json, dict):
        merged.update(row.value_json)
    return merged


def update_platform_settings(db: Session, updates: dict) -> dict:
    current = get_platform_settings(db)
    current.update({k: v for k, v in updates.items() if v is not None})
    row = db.get(SystemConfig, "platform_settings")
    if row is None:
        row = SystemConfig(key="platform_settings", value_json=current)
        db.add(row)
    else:
        row.value_json = current
    db.commit()
    db.refresh(row)
    return row.value_json
