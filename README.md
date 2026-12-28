# Podcast Research Agent

Ask questions across a podcast library, or hand it a research question and get back a written report. Every claim links to the passage in the transcript it came from.

## Try the demo live

### 👉 [Open the demo](https://frontend-lemon-theta-t9ee45vajt.vercel.app)

No install or sign-up needed. The library has 73 episodes, including All-In, Lex Fridman, Dwarkesh and Y Combinator.

![Podcast research agent](assets/screenshot.png)

## What it does

- **Find an episode.** Describe a topic, a guest, or a half-remembered idea.
- **Ask about one episode, or all of them.** The agent decides what to search and read, and you can see each step. Click a source number to read the passage.
- **Run deep research.** For questions that span many episodes, agents read them side by side and write a report. You watch it happen, and can stop it at any point.
- **Keep what it makes.** Reports and tables open beside the chat, are versioned as you ask for changes, and download as Markdown or CSV.

## How it works

```mermaid
flowchart LR
  UI[React app] --> API[FastAPI]
  API --> Chat[Chat agent]
  Chat --> Tools[Library tools<br/>search, read, grep]
  Chat -- start research --> T[Temporal workflow]
  T --> P[Planner] --> R[Readers<br/>one per episode, in parallel] --> W[Writer] --> C{Quote check<br/>and grader}
  C -- problems found --> W
  C -- done --> A[Report and tables]
  Tools --> PG[(Postgres)]
  Tools --> V[(Pinecone)]
  R --> Tools
```

- **One chat agent** ([Pydantic AI](https://ai.pydantic.dev)) with typed tools for searching, reading and grepping transcripts. The same tools are available to other clients through an MCP server.
- **Research runs as a durable workflow** on [Temporal](https://temporal.io). If the server restarts partway through, the run picks up where it left off, without paying again for episodes it has already read.
- **Quotes are checked by code, not by a model.** Each quote must match its cited passage word for word. A failed check goes back to the writer, and any quote that still doesn't match loses its quotation marks.
- **A separate grader** scores each draft for coverage, faithfulness and disagreements, and can send it back for up to two revisions.
- **Charts and tables run in a sandbox:** a Docker container with no network access.
- **Actions that leave the app,** such as saving to Notion or sending email, always wait for your approval.

Search combines meaning and exact keywords, then re-ranks the results. On 120 test queries, the right episode came first 82% of the time and in the top 5 93% of the time.

## Project layout

| Folder | What's in it |
|---|---|
| `backend/agents` | Chat agent, research agents, citation checks |
| `backend/workflows` | The research workflow and its worker |
| `backend/tools`, `backend/mcp_server` | Library tools and the MCP server |
| `backend/sandbox` | Isolated code execution |
| `backend/search`, `backend/api` | Hybrid search and the HTTP API |
| `web` | The web app |
| `frontend` | The original web app, kept for reference |
| `eval` | Search benchmarks and the research evaluation |

## Getting started

**Requirements:** Python 3.12, Node.js, Docker, [Ollama](https://ollama.com), and API keys for Pinecone, Anthropic, and Spotify.

```bash
# Install
pip install -e ".[dev]"
cd web && npm install && cd ..
ollama pull nomic-embed-text

# Configure
cp deploy/env.example deploy/.env                        # choose a database password
cp config/env/config.env.example config/env/config.env   # add Spotify and Anthropic keys
cat > .env <<'EOF'
PINECONE_API_KEY=your-key
ANTHROPIC_API_KEY=your-key
PODCAST_DATABASE_URL=postgresql+asyncpg://podcast:your-password@127.0.0.1:5433/podcast
EOF
set -a; source .env; set +a      # repeat in each new terminal

# Postgres, Temporal and the sandbox image
docker compose -f deploy/compose.yaml up -d
docker build -t podcast-qna-sandbox:1 backend/sandbox/image
alembic upgrade head

# Collect and index episodes, then load them into Postgres
python collect_podcasts.py --limit 10
cd backend && python -c "from search.podcast_semantic_search_complete import PodcastTwoTierSearch; PodcastTwoTierSearch().index_all_podcasts_enhanced('../data/transcripts')" && cd ..
python backend/db/import_sqlite.py
```

Then run each of these in its own terminal:

```bash
python run_server.py                             # API on http://localhost:3000
cd backend && python -m workflows.worker         # research worker
cd web && npm run dev                            # app on http://localhost:5173
```

Run the tests with `pytest`. Tests that need Postgres or Docker are skipped when those aren't running.
