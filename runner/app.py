import asyncio
import json
import logging
import os
import struct
import uuid
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)s}',
)
logger = logging.getLogger("ocj.runner")

RUNNER_MODE = os.getenv("RUNNER_MODE", "docker").lower()
SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "ocj-sandbox:latest")
PISTON_URL = os.getenv("PISTON_URL", "http://piston:2000").rstrip("/")
DOCKER_BIN = os.getenv("DOCKER_BIN", "docker")

SUPPORTED_RUNTIMES = [
    {"language": "python", "version": "3.12", "aliases": ["py", "python3"]},
    {"language": "cpp", "version": "17", "aliases": ["c++", "g++"]},
    {"language": "c", "version": "17", "aliases": ["gcc"]},
    {"language": "java", "version": "17", "aliases": ["openjdk"]},
    {"language": "javascript", "version": "20", "aliases": ["js", "node"]},
]
LANG_ALIAS_MAP = {
    "python": "python",
    "py": "python",
    "python3": "python",
    "cpp": "cpp",
    "c++": "cpp",
    "g++": "cpp",
    "c": "c",
    "gcc": "c",
    "java": "java",
    "javascript": "javascript",
    "js": "javascript",
    "node": "javascript",
}
COMPILED_LANGS = {"c", "cpp", "java"}


class ExecuteFile(BaseModel):
    name: str | None = None
    content: str


class PistonExecuteRequest(BaseModel):
    language: str
    version: str = "*"
    files: list[ExecuteFile]
    stdin: str = ""
    compile_timeout: int = 15000
    run_timeout: int = 3000
    compile_memory_limit: int = -1
    run_memory_limit: int = -1


class BatchTestCase(BaseModel):
    test_case_id: str
    stdin: str = ""


class BatchExecuteRequest(BaseModel):
    language: Literal["python", "cpp", "c", "java", "javascript"]
    source_code: str
    time_limit_ms: int = Field(default=2000, ge=100, le=30000)
    memory_limit_mb: int = Field(default=256, ge=16, le=2048)
    output_limit_bytes: int = Field(default=65536, ge=1024, le=4194304)
    stop_on_first_fail: bool = False
    test_cases: list[BatchTestCase]


def normalize_lang(lang: str) -> str:
    norm = LANG_ALIAS_MAP.get(lang.lower().strip())
    if not norm:
        raise HTTPException(status_code=400, detail=f"Unsupported language: {lang}")
    return norm


def build_ocj_payload(
    mode: str,
    language: str,
    time_limit_ms: int,
    mem_limit_kb: int,
    out_limit_bytes: int,
    code_bytes: bytes,
    stdin_bytes: bytes,
) -> bytes:
    lang_b = language.encode("utf-8")
    return (
        b"OCJ1"
        + mode.encode("ascii")
        + struct.pack("!B", len(lang_b))
        + lang_b
        + struct.pack(
            "!IIII",
            time_limit_ms,
            mem_limit_kb,
            out_limit_bytes,
            len(code_bytes),
        )
        + code_bytes
        + struct.pack("!I", len(stdin_bytes))
        + stdin_bytes
    )


def parse_ocj_output(raw: bytes) -> dict[str, Any]:
    if len(raw) < 30 or raw[:4] != b"OCJR":
        raise RuntimeError(f"Malformed sandbox output (len={len(raw)})")
    exit_code, term_signal = struct.unpack("!ii", raw[4:12])
    timed_out = raw[12] == 1
    ole = raw[13] == 1
    time_ms, memory_kb, out_len, err_len = struct.unpack("!IIII", raw[14:30])
    pos = 30
    stdout_bytes = raw[pos : pos + out_len]
    pos += out_len
    stderr_bytes = raw[pos : pos + err_len]
    return {
        "exit_code": exit_code,
        "signal": term_signal,
        "timed_out": timed_out,
        "ole": ole,
        "time_ms": time_ms,
        "memory_kb": memory_kb,
        "stdout": stdout_bytes.decode("utf-8", errors="replace"),
        "stderr": stderr_bytes.decode("utf-8", errors="replace"),
        "raw_stdout": stdout_bytes,
    }


async def run_in_disposable_container(
    mode: str,
    language: str,
    code_bytes: bytes,
    stdin_bytes: bytes,
    time_limit_ms: int,
    memory_limit_mb: int,
    output_limit_bytes: int,
) -> dict[str, Any]:
    """Spawn a fresh, hardened disposable Docker container for a single compile or run."""
    container_name = f"ocj-run-{uuid.uuid4().hex[:12]}"
    # Give JVM/V8 small runtime cgroup cushion while enforcing limit in process & measurement
    cgroup_mem_mb = memory_limit_mb
    if mode == "C":
        cgroup_mem_mb = max(512, memory_limit_mb)
    elif language == "java":
        cgroup_mem_mb = memory_limit_mb + 96
    elif language == "javascript":
        cgroup_mem_mb = memory_limit_mb + 48

    payload = build_ocj_payload(
        mode=mode,
        language=language,
        time_limit_ms=time_limit_ms,
        mem_limit_kb=memory_limit_mb * 1024,
        out_limit_bytes=output_limit_bytes,
        code_bytes=code_bytes,
        stdin_bytes=stdin_bytes,
    )

    cmd = [
        DOCKER_BIN,
        "run",
        "-i",
        "--name",
        container_name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--pids-limit=32",
        "--cpus=1.0",
        f"--memory={cgroup_mem_mb}m",
        f"--memory-swap={cgroup_mem_mb}m",
        "--tmpfs",
        "/work:rw,exec,nosuid,nodev,size=64m,uid=65534,gid=65534",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=16m,uid=65534,gid=65534",
        "--env",
        "PATH=/usr/local/bin:/usr/bin:/bin",
        SANDBOX_IMAGE,
    ]

    outer_timeout_s = max(5.0, (time_limit_ms / 1000.0) + 5.0)
    oom_killed = False

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        stdout_data, stderr_data = await asyncio.wait_for(
            proc.communicate(input=payload),
            timeout=outer_timeout_s,
        )
    except asyncio.TimeoutError:
        try:
            kill_proc = await asyncio.create_subprocess_exec(
                DOCKER_BIN, "kill", container_name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await kill_proc.wait()
        finally:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
        await _cleanup_container(container_name)
        return {
            "exit_code": 137,
            "signal": 9,
            "timed_out": True,
            "ole": False,
            "oom_killed": False,
            "time_ms": time_limit_ms,
            "memory_kb": 0,
            "stdout": "",
            "stderr": "Time Limit Exceeded",
            "raw_stdout": b"",
        }

    oom_killed = await _inspect_oom(container_name)
    await _cleanup_container(container_name)

    if proc.returncode != 0 or not stdout_data.startswith(b"OCJR"):
        if oom_killed:
            return {
                "exit_code": 137,
                "signal": 9,
                "timed_out": False,
                "ole": False,
                "oom_killed": True,
                "time_ms": 0,
                "memory_kb": memory_limit_mb * 1024,
                "stdout": "",
                "stderr": "Memory Limit Exceeded",
                "raw_stdout": b"",
            }
        err_txt = stderr_data.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Sandbox container failure (rc={proc.returncode}): {err_txt}")

    parsed = parse_ocj_output(stdout_data)
    parsed["oom_killed"] = oom_killed or (
        parsed["memory_kb"] > memory_limit_mb * 1024
        or "OutOfMemoryError" in parsed["stderr"]
        or "JavaScript heap out of memory" in parsed["stderr"]
        or "MemoryError" in parsed["stderr"]
    )
    return parsed


async def _inspect_oom(container_name: str) -> bool:
    try:
        p = await asyncio.create_subprocess_exec(
            DOCKER_BIN, "inspect", "-f", "{{.State.OOMKilled}}", container_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(p.communicate(), timeout=3.0)
        return out.strip().lower() == b"true"
    except Exception:
        return False


async def _cleanup_container(container_name: str) -> None:
    try:
        p = await asyncio.create_subprocess_exec(
            DOCKER_BIN, "rm", "-f", container_name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(p.wait(), timeout=5.0)
    except Exception:
        pass


def classify_run_status(res: dict[str, Any]) -> str:
    if res.get("oom_killed"):
        return "MLE"
    if res.get("ole"):
        return "OLE"
    if res.get("timed_out"):
        return "TLE"
    if res.get("exit_code", 0) != 0 or res.get("signal", 0) != 0:
        return "RE"
    return "OK"


app = FastAPI(title="OCJ Sandbox Runner", version="1.0.0")


@app.get("/health")
async def health() -> dict[str, Any]:
    if RUNNER_MODE == "piston":
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(f"{PISTON_URL}/api/v2/runtimes")
                r.raise_for_status()
            return {"status": "ok", "mode": "piston", "runtimes": SUPPORTED_RUNTIMES}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Piston unreachable: {exc}")

    try:
        p = await asyncio.create_subprocess_exec(
            DOCKER_BIN, "image", "inspect", SANDBOX_IMAGE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err = await asyncio.wait_for(p.communicate(), timeout=5.0)
        if p.returncode != 0:
            raise RuntimeError(err.decode("utf-8", errors="replace"))
        return {"status": "ok", "mode": "docker", "sandbox_image": SANDBOX_IMAGE}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Docker sandbox unavailable: {exc}")


@app.get("/api/v2/runtimes")
async def get_runtimes() -> list[dict[str, Any]]:
    if RUNNER_MODE == "piston":
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{PISTON_URL}/api/v2/runtimes")
            r.raise_for_status()
            return r.json()
    return SUPPORTED_RUNTIMES


@app.post("/api/v2/execute")
async def piston_execute(req: PistonExecuteRequest) -> dict[str, Any]:
    if RUNNER_MODE == "piston":
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(f"{PISTON_URL}/api/v2/execute", json=req.model_dump())
            r.raise_for_status()
            return r.json()

    if not req.files:
        raise HTTPException(status_code=400, detail="At least one file is required")

    lang = normalize_lang(req.language)
    source_bytes = req.files[0].content.encode("utf-8")
    stdin_bytes = req.stdin.encode("utf-8")
    mem_mb = 256 if req.run_memory_limit <= 0 else max(16, req.run_memory_limit // (1024 * 1024))

    compile_info = None
    run_payload = source_bytes

    if lang in COMPILED_LANGS:
        cres = await run_in_disposable_container(
            mode="C",
            language=lang,
            code_bytes=source_bytes,
            stdin_bytes=b"",
            time_limit_ms=req.compile_timeout,
            memory_limit_mb=512,
            output_limit_bytes=1048576,
        )
        compile_info = {
            "stdout": "",
            "stderr": cres["stderr"],
            "code": cres["exit_code"],
            "signal": cres["signal"] or None,
            "output": cres["stderr"],
        }
        if cres["exit_code"] != 0 or cres["timed_out"]:
            return {
                "language": lang,
                "version": "1.0",
                "compile": compile_info,
                "run": {"stdout": "", "stderr": "", "code": 0, "signal": None, "output": ""},
            }
        run_payload = cres["raw_stdout"]

    rres = await run_in_disposable_container(
        mode="R",
        language=lang,
        code_bytes=run_payload,
        stdin_bytes=stdin_bytes,
        time_limit_ms=req.run_timeout,
        memory_limit_mb=mem_mb,
        output_limit_bytes=65536,
    )
    resp: dict[str, Any] = {
        "language": lang,
        "version": "1.0",
        "run": {
            "stdout": rres["stdout"],
            "stderr": rres["stderr"],
            "code": rres["exit_code"],
            "signal": "SIGKILL" if rres["timed_out"] or rres["oom_killed"] else None,
            "output": rres["stdout"] + rres["stderr"],
            "status": classify_run_status(rres),
            "time_ms": rres["time_ms"],
            "memory_kb": rres["memory_kb"],
        },
    }
    if compile_info is not None:
        resp["compile"] = compile_info
    return resp


@app.post("/execute-batch")
async def execute_batch(req: BatchExecuteRequest) -> dict[str, Any]:
    """Compile once (if needed) and execute each test case in a fresh disposable container."""
    lang = normalize_lang(req.language)
    source_bytes = req.source_code.encode("utf-8")
    run_payload = source_bytes
    compile_stderr = ""

    if lang in COMPILED_LANGS:
        try:
            cres = await run_in_disposable_container(
                mode="C",
                language=lang,
                code_bytes=source_bytes,
                stdin_bytes=b"",
                time_limit_ms=15000,
                memory_limit_mb=512,
                output_limit_bytes=1048576,
            )
        except Exception as exc:
            logger.error(json.dumps({"event": "compile_internal_error", "error": str(exc)}))
            raise HTTPException(status_code=500, detail=f"Runner compile failure: {exc}")

        if cres["exit_code"] != 0 or cres["timed_out"] or cres["ole"]:
            return {
                "compiled": False,
                "compile_error": cres["stderr"] or ("Compilation timed out" if cres["timed_out"] else "Compilation failed"),
                "results": [],
            }
        run_payload = cres["raw_stdout"]
        compile_stderr = cres["stderr"]

    results = []
    for tc in req.test_cases:
        try:
            rres = await run_in_disposable_container(
                mode="R",
                language=lang,
                code_bytes=run_payload,
                stdin_bytes=tc.stdin.encode("utf-8"),
                time_limit_ms=req.time_limit_ms,
                memory_limit_mb=req.memory_limit_mb,
                output_limit_bytes=req.output_limit_bytes,
            )
        except Exception as exc:
            logger.error(json.dumps({"event": "run_internal_error", "test_case_id": tc.test_case_id, "error": str(exc)}))
            raise HTTPException(status_code=500, detail=f"Runner execution failure: {exc}")

        status = classify_run_status(rres)
        results.append(
            {
                "test_case_id": tc.test_case_id,
                "status": status,
                "stdout": rres["stdout"],
                "stderr": rres["stderr"],
                "exit_code": rres["exit_code"],
                "time_ms": rres["time_ms"],
                "memory_kb": rres["memory_kb"],
            }
        )
        if req.stop_on_first_fail and status != "OK":
            break

    return {
        "compiled": True,
        "compile_error": compile_stderr,
        "results": results,
    }
