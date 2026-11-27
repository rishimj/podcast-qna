"""Run the API with a scripted model instead of Claude, for frontend work without API spend.

    API_PORT=3011 .venv/bin/python scripts/dev_scripted_api.py

Each turn: search the first pinned episode (or episode 7), answer with a real verbatim quote and
citation from the top hit, and write a markdown artifact. If the user says "notion", it asks to
save to Notion instead, to exercise the approval card. Everything else (tools, citation check,
storage, streaming) is the real code path.
"""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.chdir(ROOT / "backend")

import uvicorn  # noqa: E402
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart  # noqa: E402
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel  # noqa: E402

import api.v2 as v2  # noqa: E402
from agents.chat import build_chat_agent  # noqa: E402
from api.controller import app  # noqa: E402
from db.conversation_store import PostgresConversationStore  # noqa: E402
from db.session import get_sessionmaker  # noqa: E402
from tools.library import Library  # noqa: E402
from tools.search_index import PineconeSearchIndex  # noqa: E402


def script(messages, info: AgentInfo) -> ModelResponse:
    turn = [p for p in messages[-1].parts]
    prompt = next((p.content for m in messages for p in m.parts if p.part_kind == "user-prompt"), "")
    returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
    instructions = " ".join(str(getattr(m, "instructions", "") or "") for m in messages)
    episode = int(instructions.split("- e")[1].split(":")[0]) if "- e" in instructions else 7

    if "notion" in str(prompt).lower() and not returns:
        return ModelResponse(parts=[ToolCallPart("save_to_notion", {"title": "Demo note", "markdown": "# Demo\nA note."})])
    if not returns:
        return ModelResponse(parts=[ToolCallPart("search_episode", {"episode_id": episode, "query": str(prompt)})])
    if len(returns) == 1:
        hits = returns[0].content if isinstance(returns[0].content, list) else []
        if not hits:
            return ModelResponse(parts=[TextPart("I couldn't find that in the episode.")])
        top = hits[0]
        words = top["text"].split()
        quote = " ".join(words[5:17])
        summary = (f"## What the episode says\n\nThe top passage covers this directly: \"{quote}\" "
                   f"[[e{episode}:c{top['chunk_index']}]].\n\n| Passage | Score |\n|---|---|\n"
                   + "\n".join(f"| c{h['chunk_index']} | {h['score']:.2f} |" for h in hits[:3]))
        return ModelResponse(parts=[ToolCallPart("create_artifact", {"kind": "markdown", "title": "Episode notes",
                                                                     "markdown": summary})])
    first = returns[0].content if isinstance(returns[0].content, list) else []
    top = first[0]
    quote = " ".join(top["text"].split()[5:17])
    del turn
    return ModelResponse(parts=[TextPart(
        f"From the best-matching passage: \"{quote}\" [[e{episode}:c{top['chunk_index']}]]. "
        f"I put notes with the top passages in an artifact.")])


async def stream(messages, info):
    for i, part in enumerate(script(messages, info).parts):
        if isinstance(part, TextPart):
            for word in part.content.split(" "):
                yield word + " "
        else:
            yield {i: DeltaToolCall(name=part.tool_name, json_args=json.dumps(part.args), tool_call_id=part.tool_call_id)}


def services():
    if not hasattr(services, "cached"):
        sessions = get_sessionmaker()
        library = Library(sessions, PineconeSearchIndex())
        services.cached = SimpleNamespace(sessions=sessions, library=library, store=PostgresConversationStore(sessions),
                                          agent=build_chat_agent(library, FunctionModel(script, stream_function=stream)))
    return services.cached


v2.services = services

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("API_PORT", "3011")))
