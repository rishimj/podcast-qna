"""Run agent-written Python in a hardened, throwaway container on a per-session workspace.

Why a container: the research agent writes code nobody reviews before it runs, and transcript
text could try to steer it. Without isolation that code would run as the API's user, with its
secrets, network and the other services on the VM. Each call gets:

- no network (`--network none`), so no exfiltration and no API access;
- a read-only root filesystem, a non-root user, all capabilities dropped, no privilege escalation;
- CPU, memory, PID and wall-clock limits, and at most two runs at once;
- the session's workspace mounted read-write at /workspace (persists across runs and
  follow-ups), and the catalog export mounted read-only at /data.

Every run is logged with a hash of its code, and the script itself is kept in the workspace.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
from pathlib import Path

from pydantic import BaseModel

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
WORKSPACES = Path(os.getenv("PODCAST_WORKSPACES", ROOT / "data" / "workspaces"))
CATALOG = WORKSPACES / "_catalog"
IMAGE = os.getenv("SANDBOX_IMAGE", "podcast-qna-sandbox:1")
RUNTIME = os.getenv("SANDBOX_RUNTIME")  # "runsc" for gVisor where installed
TIMEOUT_S = 60
MAX_OUTPUT_CHARS = 20_000
QUOTA_BYTES = 200 * 1024 * 1024
MAX_CODE_CHARS = 20_000
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_running = asyncio.Semaphore(2)


class SandboxResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False
    files: list[str] = []


class SandboxError(Exception):
    pass


def workspace_dir(session_id: str) -> Path:
    if not _SESSION_ID.match(session_id):
        raise SandboxError("invalid session id")
    path = WORKSPACES / session_id
    for sub in ("findings", "scripts", "data", "out"):
        (path / sub).mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o777)  # the container's non-root user writes here
    for sub in ("findings", "scripts", "data", "out"):
        os.chmod(path / sub, 0o777)
    return path


def workspace_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def workspace_files(path: Path) -> list[str]:
    return sorted(str(f.relative_to(path)) for f in path.rglob("*") if f.is_file())


def docker_command(session_id: str, workspace: Path, script: str) -> list[str]:
    command = [
        "docker", "run", "--rm",
        "--name", f"sandbox-{session_id[:24]}-{uuid.uuid4().hex[:6]}",
        "--network", "none",
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--user", "1000:1000",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "256",
        "--memory", "2g", "--memory-swap", "2g",
        "--cpus", "1",
        "-v", f"{workspace}:/workspace:rw",
        "-v", f"{CATALOG}:/data:ro",
        "-w", "/workspace",
    ]
    if RUNTIME:
        command += ["--runtime", RUNTIME]
    return command + [IMAGE, "python", f"scripts/{script}"]


async def run_python(session_id: str, code: str, timeout_s: int = TIMEOUT_S) -> SandboxResult:
    if len(code) > MAX_CODE_CHARS:
        raise SandboxError(f"code is longer than {MAX_CODE_CHARS} characters")
    workspace = workspace_dir(session_id)
    CATALOG.mkdir(parents=True, exist_ok=True)
    if workspace_size(workspace) > QUOTA_BYTES:
        raise SandboxError("the workspace is over its 200 MB quota")

    digest = hashlib.sha256(code.encode()).hexdigest()[:16]
    script = f"{time.strftime('%Y%m%d-%H%M%S')}-{digest}.py"
    (workspace / "scripts" / script).write_text(code)
    before = set(workspace_files(workspace))
    command = docker_command(session_id, workspace, script)

    async with _running:
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        timed_out = False
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout_s)
        except asyncio.TimeoutError:
            timed_out = True
            kill = await asyncio.create_subprocess_exec("docker", "kill", command[command.index("--name") + 1],
                                                        stdout=asyncio.subprocess.DEVNULL,
                                                        stderr=asyncio.subprocess.DEVNULL)
            await kill.wait()
            stdout, stderr = await process.communicate()
        duration = time.monotonic() - started

    result = SandboxResult(
        exit_code=process.returncode if process.returncode is not None else -1,
        stdout=stdout.decode(errors="replace")[-MAX_OUTPUT_CHARS:],
        stderr=stderr.decode(errors="replace")[-MAX_OUTPUT_CHARS:],
        duration_s=round(duration, 2),
        timed_out=timed_out,
        files=sorted(set(workspace_files(workspace)) - before - {f"scripts/{script}"}),
    )
    logger.info("sandbox run %s", json.dumps({"session": session_id, "code_sha": digest,
                                              "exit": result.exit_code, "seconds": result.duration_s,
                                              "timed_out": timed_out}))
    return result
