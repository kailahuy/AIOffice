# AVCO – AI Virtual Company (Backend v0.3.10)

AVCO is a local-first Hybrid AI company starter for macOS Apple Silicon.

## What is included
- 6 departments and 48 agent profiles.
- 300 skill definitions in YAML.
- Shared Agent Runtime and Skill Registry.
- Local Ollama and Cloud OpenAI provider routing, with configurable local inference timeout, output-token budget, context size and model keep-alive.
- FastAPI endpoints for departments, agents, skills, tasks, projects and events.
- Multi-Agent execution with per-Agent RUNNING / COMPLETED / FAILED persistence.
- Evidence policy that separates VERIFIED, ASSUMPTION, PROPOSED and NEEDS_EVIDENCE claims.
- Mandatory five-department team for video ads: Research, Marketing, Creative, Production and Quality.
- Quality Gate blocks COMPLETED status unless the reviewer returns a valid PASS and deterministic duration checks pass. Research verification checklists may remain NEEDS_EVIDENCE when no browser is connected; creative concepts are treated as proposals, while unsupported factual claims in public-facing copy remain blocking.
- When a total-duration marker is omitted, AVCO can validate a complete contiguous timeline from scene intervals, requiring it to start at zero and end exactly at the requested duration.
- Explicit user-prohibited product claims are checked deterministically across Marketing, Creative and Production outputs. Editorial warnings such as 'Avoid using terms like premium ... without evidence' are treated as non-public-facing mentions at sentence level, while separate positive assertions remain blocking. A validated Production total-duration marker or contiguous timeline overrides QA objections that rely only on unavailable web search.
- QA verdicts use provider JSON mode (Ollama `format: json`, OpenAI JSON response format), followed by one schema-repair attempt if the model returns the wrong JSON shape. A failed repair safely retains the original provider and records a valid REVIEW_REQUIRED fallback.
- Production gets one corrective generation attempt when it omits or mismatches the explicit whole-video duration marker; the Quality Gate still blocks approval unless the marker is confirmed.
- Video duration validation checks only explicit whole-video total markers (`TOTAL_DURATION_SECONDS` or a labelled total), not individual shot durations.
- API failures now log full server tracebacks and return an exception type even when the underlying error has an empty message.
- Unit tests for mandatory role coverage, duration parsing and Quality Gate decisions.
- Project task history endpoint: `GET /api/projects/{project_id}/tasks`.
- SQLite by default for zero-friction first run; optional PostgreSQL profile in Docker Compose.

**Important:** The 300 skills are a catalog with a common LLM-backed execution interface. The current Research skill does not have a connected browser/search tool; it must not claim web research was performed. The evidence policy improves claim discipline but does not independently verify facts. External actions (video rendering, email sending, publishing, browser automation, etc.) need dedicated, permissioned tool handlers before production use. A failed or unclear Quality Gate leaves the Project in `REVIEW_REQUIRED`, not `COMPLETED`.

## 1. Requirements
- macOS on Apple Silicon
- Python 3.11+
- Ollama (for local model) or an OpenAI API key
- Optional Docker Desktop

## 2. Start local API
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000/docs

## 3. Local LLM with Ollama
Install Ollama for macOS, then:
```bash
ollama pull qwen2.5:7b
ollama serve
```
Set `DEFAULT_PROVIDER=local` in `backend/.env`. Ollama defaults are a 600-second request timeout, 1,200 generated tokens, 8,192 context tokens and a 30-minute model keep-alive. Override with `OLLAMA_TIMEOUT_SECONDS`, `OLLAMA_NUM_PREDICT`, `OLLAMA_NUM_CTX` and `OLLAMA_KEEP_ALIVE` when needed.

For Apple Silicon, choose a model that fits unified memory. A 7B/8B quantized model is a reasonable starting point on many machines; actual speed depends on RAM and model quantization.

## 4. Cloud LLM
Set in `backend/.env`:
```env
OPENAI_API_KEY=your_key
OPENAI_MODEL=gpt-4.1-mini
DEFAULT_PROVIDER=cloud
```
Never commit `.env` or expose the API key in Angular/browser code.

## 5. Test API
```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/departments
curl http://127.0.0.1:8000/api/agents
curl http://127.0.0.1:8000/api/skills
curl -X POST http://127.0.0.1:8000/api/tasks \
  -H 'Content-Type: application/json' \
  -d '{"request":"Lập kế hoạch video quảng cáo cà phê đóng chai 30 giây","provider":"local"}'
```

## 6. Run backend unit tests
From the repository root:
```bash
cd backend
source .venv/bin/activate
python3 -m unittest discover -s tests -v
```
GitHub Actions runs the same tests on pushes and pull requests to `dev`.

## 7. PostgreSQL profile (optional)
Set `DATABASE_URL` to:
`postgresql+psycopg://avco:change-this-password@localhost:5432/avco`
Then run:
```bash
docker compose --profile postgres up -d postgres
```
Use a real secret, not the example password.

## API
- `GET /health`
- `GET /api/departments`
- `GET /api/agents`
- `GET /api/skills`
- `POST /api/tasks`
- `GET /api/projects`
- `GET /api/events`
- `GET /api/projects/{project_id}/tasks`

## Architecture notes
The starter uses a simple synchronous request/response execution path to prove the end-to-end flow. Before production, add durable background workflows (LangGraph checkpointing / Temporal), Redis-backed queue workers, WebSocket event streaming, migrations, auth/RBAC, sandboxed tool execution, budget enforcement, observability and backup/restore.
