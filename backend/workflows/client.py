"""Temporal client for the API side: start research runs by workflow name, so the API process
never imports the agents or activities."""

from __future__ import annotations

import os
from datetime import timedelta

from pydantic_ai.durable_exec.temporal import PydanticAIPlugin
from temporalio.client import Client

from agents.research.models import ResearchRequest

TASK_QUEUE = "research"
_client: Client | None = None


def temporal_address() -> str:
    return os.getenv("TEMPORAL_ADDRESS", "127.0.0.1:7233")


async def get_client() -> Client:
    global _client
    if _client is None:
        _client = await Client.connect(temporal_address(), plugins=[PydanticAIPlugin()])
    return _client


async def start_research(request: ResearchRequest) -> str:
    client = await get_client()
    handle = await client.start_workflow("ResearchWorkflow", request, id=request.run_id, task_queue=TASK_QUEUE,
                                         execution_timeout=timedelta(minutes=30))
    return handle.id


async def cancel_research(run_id: str) -> None:
    await (await get_client()).get_workflow_handle(run_id).cancel()
