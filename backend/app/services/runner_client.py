import time
from typing import Any
import httpx

from app.config import get_settings


class RunnerUnavailableError(RuntimeError):
    pass


def execute_single(
    language: str,
    source_code: str,
    stdin: str,
    time_limit_ms: int = 2000,
    memory_limit_mb: int = 256,
    output_limit_bytes: int = 65536,
) -> dict[str, Any]:
    res = execute_batch(
        language=language,
        source_code=source_code,
        test_cases=[{"test_case_id": "single", "stdin": stdin}],
        time_limit_ms=time_limit_ms,
        memory_limit_mb=memory_limit_mb,
        output_limit_bytes=output_limit_bytes,
        stop_on_first_fail=False,
    )
    if not res["compiled"]:
        return {
            "compiled": False,
            "compile_error": res.get("compile_error", ""),
            "status": "CE",
            "stdout": "",
            "stderr": res.get("compile_error", ""),
            "time_ms": 0,
            "memory_kb": 0,
        }
    first = res["results"][0]
    return {
        "compiled": True,
        "compile_error": "",
        **first,
    }


def execute_batch(
    language: str,
    source_code: str,
    test_cases: list[dict[str, str]],
    time_limit_ms: int = 2000,
    memory_limit_mb: int = 256,
    output_limit_bytes: int = 65536,
    stop_on_first_fail: bool = False,
    retries: int = 2,
) -> dict[str, Any]:
    settings = get_settings()
    url = f"{settings.RUNNER_URL.rstrip('/')}/execute-batch"
    payload = {
        "language": language,
        "source_code": source_code,
        "time_limit_ms": time_limit_ms,
        "memory_limit_mb": memory_limit_mb,
        "output_limit_bytes": output_limit_bytes,
        "stop_on_first_fail": stop_on_first_fail,
        "test_cases": test_cases,
    }

    last_err: Exception | None = None
    timeout_s = max(30.0, len(test_cases) * (time_limit_ms / 1000.0 + 3.0) + 15.0)
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(0.5 * (attempt + 1))

    raise RunnerUnavailableError(f"Execution runner failed after {retries + 1} attempts: {last_err}")


def check_runner_health() -> dict[str, Any]:
    settings = get_settings()
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{settings.RUNNER_URL.rstrip('/')}/health")
            resp.raise_for_status()
            return {"ok": True, "details": resp.json()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
