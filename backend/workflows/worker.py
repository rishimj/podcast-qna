"""The research worker: runs research workflows and their activities, separately from the API,
so research load can't stall chat.

    cd backend && ../.venv/bin/python -m workflows.worker
"""

from __future__ import annotations

import asyncio
import logging

from dotenv import load_dotenv
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from agents.research.agents import build_agents
from workflows import activities
from workflows.client import TASK_QUEUE, get_client
from workflows import research


def build_worker(client, agents=None) -> Worker:
    # Unsandboxed: the agents are attached to the workflow class at runtime (configure), which the sandbox's
    # module re-import can't follow. The workflow code itself does no I/O and uses no clocks or
    # randomness; all of that is in activities.
    return Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[research.configure(agents or build_agents())],
        activities=activities.ALL,
        workflow_runner=UnsandboxedWorkflowRunner(),
        max_concurrent_activities=20,
    )


async def main() -> None:
    from search.claude_llm import load_project_env

    load_dotenv()
    load_project_env()
    logging.basicConfig(level=logging.INFO)
    worker = build_worker(await get_client())
    logging.getLogger(__name__).info("research worker listening on task queue %r", TASK_QUEUE)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
