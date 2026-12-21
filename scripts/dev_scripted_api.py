"""Run the API, plus a research worker, with scripted models instead of Claude, for frontend work
without API spend.

    API_PORT=3011 .venv/bin/python scripts/dev_scripted_api.py

Chat turns: search the first pinned episode (or episode 7), answer with a real verbatim quote and
citation, and write a markdown artifact. "notion" in the message asks to save to Notion (the
approval card); "research" starts a research run. Research runs use scripted planner, reader,
writer and grader models over the real library. Everything else (tools, citation checks,
Postgres, Temporal, the sandbox, streaming) is the real code path. Needs Temporal running.
"""

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.chdir(ROOT / "backend")

import uvicorn  # noqa: E402
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart  # noqa: E402
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel  # noqa: E402

import api.v2 as v2  # noqa: E402
from agents.chat import build_chat_agent  # noqa: E402
from agents.research.agents import build_agents  # noqa: E402
from api.controller import app  # noqa: E402
from db.conversation_store import PostgresConversationStore  # noqa: E402
from db.session import get_sessionmaker  # noqa: E402
from tools.library import Library  # noqa: E402
from tools.search_index import PineconeSearchIndex  # noqa: E402

MARK = re.compile(r"⟦c(\d+)⟧")


def this_turn(messages):
    """The latest user prompt and the tool results since it."""
    last = max(i for i, m in enumerate(messages) for p in m.parts if isinstance(p, UserPromptPart))
    prompt = next(p.content for p in messages[last].parts if isinstance(p, UserPromptPart))
    returns = [p for m in messages[last:] for p in m.parts if isinstance(p, ToolReturnPart)]
    return str(prompt), returns


def say(text):
    return ModelResponse(parts=[TextPart(text)])


def call(tool, **args):
    return ModelResponse(parts=[ToolCallPart(tool, args)])


def output(info: AgentInfo, **args):
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])


def quote_from(hit_text):
    return " ".join(hit_text.split()[5:17])


# --- chat ---------------------------------------------------------------------------------

def chat(messages, info: AgentInfo) -> ModelResponse:
    prompt, returns = this_turn(messages)
    instructions = " ".join(str(getattr(m, "instructions", "") or "") for m in messages)
    pinned = re.search(r"- e(\d+):", instructions)
    episode = int(pinned[1]) if pinned else 7

    if "research" in prompt.lower():
        if not returns:
            return call("start_research", question=prompt)
        result = returns[-1].content
        return say("Research is running; progress and the report will appear here." if "run_id" in result
                   else f"I couldn't start research: {result.get('error')}")
    if "notion" in prompt.lower() and not returns:
        return call("save_to_notion", title="Demo note", markdown="# Demo\nA note.")
    if not returns:
        return call("search_episode", episode_id=episode, query=prompt)
    hits = returns[0].content if isinstance(returns[0].content, list) else []
    if not hits:
        return say("I couldn't find that in the episode.")
    top = hits[0]
    if len(returns) == 1:
        notes = (f"## What the episode says\n\nThe top passage covers this directly: \"{quote_from(top['text'])}\" "
                 f"[[e{episode}:c{top['chunk_index']}]].\n\n| Passage | Score |\n|---|---|\n"
                 + "\n".join(f"| c{h['chunk_index']} | {h['score']:.2f} |" for h in hits[:3]))
        return call("create_artifact", kind="markdown", title="Episode notes", markdown=notes)
    return say(f"From the best-matching passage: \"{quote_from(top['text'])}\" [[e{episode}:c{top['chunk_index']}]]. "
               "I put notes with the top passages in an artifact.")


# --- research -----------------------------------------------------------------------------

def planner(messages, info):
    _, returns = this_turn(messages)
    if not returns:
        return call("list_episodes", show="Software Engineering Daily", limit=3)
    ids = [e["episode_id"] for e in returns[-1].content["episodes"]][:3]
    return output(info, approach="Read the three most recent SE Daily episodes.", episode_ids=ids,
                  reader_question="What do the guests say about building software?", needs_analysis=True)


def reader(messages, info):
    prompt, returns = this_turn(messages)
    episode = int(prompt.split()[1].rstrip(":"))
    if not returns:
        return call("read_transcript", episode_id=episode)
    text = returns[-1].content["text"]
    quotes = []
    for match in list(MARK.finditer(text))[2:4]:
        segment = MARK.split(text[match.end():], maxsplit=1)[0]
        words = segment.split()[3:15]
        if len(words) >= 6:
            quotes.append({"text": " ".join(words), "chunk_index": int(match[1])})
    return output(info, episode_id=episode, discussed=bool(quotes), summary="The guest describes their work.",
                  topics=["engineering"], findings=[{"point": "What the guest emphasizes", "quotes": quotes}])


def writer(messages, info):
    prompt, returns = this_turn(messages)
    if prompt.startswith("Revise"):
        prompt = next(str(p.content) for m in messages for p in m.parts if isinstance(p, UserPromptPart))
    findings = json.loads(prompt.split("Findings (JSON):\n", 1)[1])
    if not returns:
        return call("run_python", code=(
            "import json, glob\nrows = [json.load(open(p)) for p in glob.glob('/workspace/findings/*.json')]\n"
            "print(len(rows), 'episodes;', sum(len(r['findings']['findings']) for r in rows), 'findings')"))
    lines, table = [], []
    for o in findings:
        quote = next((q for f in o["findings"]["findings"] for q in f["quotes"]), None)
        if quote:
            lines.append(f"- **{o['title']}**: \"{quote['text']}\" [[e{o['episode_id']}:c{quote['chunk_index']}]]")
        table.append([o["episode_id"], o["title"], len(o["findings"]["findings"])])
    stdout = returns[-1].content.get("stdout", "").strip()
    return output(info, title="What SE Daily guests say", summary=f"Across the episodes read ({stdout}), guests "
                  "focus on how their teams build software.", body_markdown="\n".join(lines),
                  tables=[{"title": "Episodes read", "columns": ["episode", "title", "findings"], "rows": table}])


def grader(messages, info):
    return output(info, coverage=5, faithfulness=5, disagreements=4, feedback="none")


def streaming(fn):
    async def stream(messages, info):
        for i, part in enumerate(fn(messages, info).parts):
            if isinstance(part, TextPart):
                for word in part.content.split(" "):
                    yield word + " "
            else:
                yield {i: DeltaToolCall(name=part.tool_name, json_args=json.dumps(part.args),
                                        tool_call_id=part.tool_call_id)}
    return FunctionModel(fn, stream_function=stream)


def services():
    if not hasattr(services, "cached"):
        sessions = get_sessionmaker()
        library = Library(sessions, PineconeSearchIndex())
        services.cached = SimpleNamespace(sessions=sessions, library=library, store=PostgresConversationStore(sessions),
                                          agent=build_chat_agent(library, streaming(chat)))
    return services.cached


v2.services = services


async def main():
    from workflows.client import get_client
    from workflows.worker import build_worker

    worker = build_worker(await get_client(), build_agents(
        FunctionModel(planner), FunctionModel(reader), FunctionModel(grader), writer_model=FunctionModel(writer)))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(os.getenv("API_PORT", "3011"))))
    await asyncio.gather(server.serve(), worker.run())


if __name__ == "__main__":
    asyncio.run(main())
