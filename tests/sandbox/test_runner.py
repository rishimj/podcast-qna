"""Runs real containers. Skipped when Docker or the sandbox image isn't available."""

import shutil
import subprocess

import pytest

from sandbox import runner

pytestmark = pytest.mark.skipif(
    shutil.which("docker") is None
    or subprocess.run(["docker", "image", "inspect", runner.IMAGE], capture_output=True).returncode != 0,
    reason="needs Docker and the sandbox image (docker build -t podcast-qna-sandbox:1 backend/sandbox/image)",
)


@pytest.fixture(autouse=True)
def workspaces(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "WORKSPACES", tmp_path)
    monkeypatch.setattr(runner, "CATALOG", tmp_path / "_catalog")
    return tmp_path


async def test_runs_code_and_keeps_files_across_runs():
    first = await runner.run_python("s1", "import pandas as pd\npd.DataFrame({'a':[1,2]}).to_csv('out/t.csv')\nprint('ok')")
    assert first.exit_code == 0 and first.stdout.strip() == "ok" and first.files == ["out/t.csv"]
    second = await runner.run_python("s1", "print(open('out/t.csv').read().count(chr(10)))")
    assert second.stdout.strip() == "3"  # the workspace persisted between containers


async def test_no_network():
    result = await runner.run_python("s2", "import socket\nsocket.create_connection(('1.1.1.1', 53), timeout=3)")
    assert result.exit_code != 0 and ("Network is unreachable" in result.stderr or "Errno" in result.stderr)


async def test_read_only_root_and_non_root_user():
    result = await runner.run_python("s3", "import os\nprint(os.getuid())\nopen('/etc/x','w')")
    assert result.stdout.strip() == "1000" and result.exit_code != 0 and "Read-only" in result.stderr


async def test_no_host_secrets_visible(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-secret")  # set on the host; must not reach the container
    code = "import os\nprint(sorted(k for k in os.environ if k in {'ANTHROPIC_API_KEY','PINECONE_API_KEY','NOTION_TOKEN','SMTP_PASSWORD','MCP_TOKEN'}))"
    result = await runner.run_python("s4", code)
    assert result.stdout.strip() == "[]"


async def test_timeout_kills_the_container():
    result = await runner.run_python("s5", "while True: pass", timeout_s=3)
    assert result.timed_out


def test_rejects_bad_session_ids_and_huge_code():
    with pytest.raises(runner.SandboxError):
        runner.workspace_dir("../etc")
    with pytest.raises(runner.SandboxError):
        import asyncio
        asyncio.run(runner.run_python("s6", "x" * (runner.MAX_CODE_CHARS + 1)))
