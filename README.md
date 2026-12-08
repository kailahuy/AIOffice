# AVCO – AI Virtual Company (Backend v0.5.0)

AVCO is a local-first Hybrid AI company starter for macOS Apple Silicon.

## What is included
- 6 departments and 48 agent profiles.
- 300 skill definitions in YAML.
- Shared Agent Runtime and Skill Registry.
- Universal Task Understanding classifies requests across software, finance, data, research, creative media, writing, operations and business work; mixed-domain requests can activate multiple capability areas. Classification is advisory, not a hard-coded workflow.
- Dynamic Capability Registry maps the current Agent/Skill YAML catalogs, ranks relevant skills and suggests candidate Agents to the Project Manager. The Project Manager still selects and validates the executable plan from the full catalog.
- Generic fallback planning can select multiple relevant Agent/Skill pairs when the Project Manager returns an unusable plan; unrelated departments are not added by default.
- Local Ollama and Cloud OpenAI provider routing, with configurable local inference timeout, output-token budget, context size and model keep-alive.
- FastAPI endpoints for departments, agents, skills, tasks, projects, events, web research, capabilities and MP4 downloads.
- Angular 21 + Three.js AVCO Office command center with interactive 3D department floor, clickable Agent directory, Skill search, project/task history and task submission through the existing API.
- Research Agent web metasearch via DDGS with source IDs, URLs, publisher fields and evidence labels injected into the real multi-agent workflow.
- Structured Marketing/Creative/Production instructions for strategy, claim ledger, script, storyboard and scene-by-scene timeline.
- Local MP4 output for video-ad projects: category-neutral Pillow scene cards, FFmpeg H.264/AAC packaging and macOS `say` narration. The visual theme/title is selected from the request instead of hard-coding bottled coffee; this remains motion graphics, not generated live-action footage.
- Audio-aware video pipeline: Creative is prompted to write sufficient voice-over across scenes; after Production creates a scene timeline, AVCO pre-renders local macOS TTS and measures actual speech coverage/end position before MP4 rendering. If speech is short, the measured metrics are sent back to Creative for up to two script repairs. Final TTS is synthesized per scene and aligned to scene start times; the final MP4 audio stream is decoded and measured. Quality Gate blocks approval when measured speech covers less than 55%, when the last spoken segment ends before 90% of the timeline, or when a scene's narration exceeds its allocation. Explicit `AUDIO_MODE: silent` requests bypass narration requirements.
- Multi-Agent execution with per-Agent RUNNING / COMPLETED / FAILED persistence.
- Evidence policy that separates VERIFIED, ASSUMPTION, PROPOSED and NEEDS_EVIDENCE claims.
- Mandatory five-department team for video ads: Research, Marketing, Creative, Production and Quality.
- Quality Gate blocks COMPLETED status unless the reviewer returns a valid PASS, deterministic video/audio duration checks pass, every Production scene row contains an exact TIME_RANGE, VISUAL and VO field, narration coverage meets policy when requested, and the required local MP4 artifact exists. Search-result snippets remain unverified leads; unsupported factual claims in public-facing copy remain blocking.
- When a total-duration marker is omitted, AVCO can validate a complete contiguous timeline from scene intervals, requiring it to start at zero and end exactly at the requested duration.
- Explicit user-prohibited product claims are checked deterministically across Marketing, Creative and Production outputs; each specialist receives up to two targeted rewrite attempts before Quality Gate and MP4 rendering.
- Research uses an explicit `us-en` region and selected DDGS backends to avoid the known `wt-wt` Wikipedia hostname issue; TLS verification uses the `certifi` CA bundle or an operator-supplied `AVCO_CA_BUNDLE` file, without disabling certificate checks.
- The full test script differentiates workflow approval from live Research readiness: an approved MP4 with zero search results is reported as Research unavailable (exit code 3), not as an all-capabilities success.
- DDGS metasearch retries once after a transient provider/network error using auto provider selection; if it still fails or returns no usable items, the Research service falls back to public Google News RSS and labels those results as unverified discovery leads.
- Prohibited-claim checks distinguish internal audience/market analysis from product claims; after two rewrite attempts, remaining disallowed ad-copy sentences are neutralized or removed deterministically before the final Quality Gate and local render.
- Prohibited-claim checks distinguish internal audience/market analysis from product claims; explicit Value Proposition, Key Message and public-facing copy remain in scope.
- DDGS metasearch retries once after a transient provider/network error using auto provider selection; the Research workflow accepts an explicit concise RESEARCH_QUERY field instead of searching the entire task prompt.
- Explicit user-prohibited product claims are checked deterministically across Marketing, Creative and Production outputs. Editorial warnings such as 'Avoid using terms like premium ... without evidence' are treated as non-public-facing mentions at sentence level, while separate positive assertions remain blocking. A validated Production total-duration marker or contiguous timeline overrides QA objections that rely only on unavailable web search.
- QA verdicts use provider JSON mode (Ollama `format: json`, OpenAI JSON response format), followed by one schema-repair attempt if the model returns the wrong JSON shape. A failed repair safely retains the original provider and records a valid REVIEW_REQUIRED fallback.
- Production gets one corrective generation attempt when it omits or mismatches the explicit whole-video duration marker; the Quality Gate still blocks approval unless the marker is confirmed.
- Video duration validation checks only explicit whole-video total markers (`TOTAL_DURATION_SECONDS` or a labelled total), not individual shot durations.
- API failures now log full server tracebacks and return an exception type even when the underlying error has an empty message.
- Unit tests for mandatory role coverage, duration parsing and Quality Gate decisions.
- Project task history endpoint: `GET /api/projects/{project_id}/tasks`.
- SQLite by default for zero-friction first run; optional PostgreSQL profile in Docker Compose.

**Important capability boundaries:** The 300 skills are a catalog with a common LLM-backed execution interface; only the integrations documented here are executable. DDGS metasearch discovers public sources, but titles/snippets are not independently verified and may be rate-limited or unavailable. Research must cite supplied source IDs and mark unsupported claims `NEEDS_EVIDENCE`. The local renderer creates category-neutral illustrated scene cards and optional macOS `say` narration; it is **not** a photorealistic diffusion text-to-video model. Its narration coverage metric measures synthesized speech, not music or ambient sound. Background music generation/mixing and real industry-specific footage still require a separate media provider or supplied assets. True generative video, external publishing, email sending and browser automation require separate providers, credentials and permissioned handlers. The Angular 3D Office command center is available in the frontend/ directory. It visualizes the shared Agent Runtime and persisted backend events; the 48 profiles are not 48 separate operating-system processes. A failed or unclear Quality Gate leaves the Project in `REVIEW_REQUIRED`, not `COMPLETED`.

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

## 5. Task understanding and dynamic capability planning

Preview how AVCO interprets an arbitrary task before execution:
```bash
curl -X POST http://127.0.0.1:8000/api/tasks/understand \
  -H 'Content-Type: application/json' \
  -d '{"request":"Phân tích chi tiêu gia đình và tạo dashboard theo tháng"}'
```

The response includes detected intents, requested artifact hints, the current Agent/Skill catalog size and ranked capability suggestions. These are advisory signals; the Project Manager uses the original request and the full allowed Agent catalog to build the actual dependency-ordered workflow. Video advertisements retain their dedicated cross-functional production flow; other request types do not inherit that video team.

## 6. Research and video capabilities

Check active integrations:
```bash
curl http://127.0.0.1:8000/api/capabilities
```

Search the public web (search results are unverified leads):
```bash
curl -X POST http://127.0.0.1:8000/api/research/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"bottled coffee market Vietnam","max_results":6,"kind":"text"}'
```

When a video-ad task runs, Research receives search results, Production renders a local MP4 to `backend/data/videos/`, and Quality Gate checks the render status, file size and requested duration. Download a project's video:
```bash
curl -L http://127.0.0.1:8000/api/projects/1/video -o project-1.mp4
```

The optional narration voice can be selected on macOS with `AVCO_TTS_VOICE` in the backend process environment. Without a usable voice, the MP4 still contains an audio track but it may be silent.

## 7. Test API
```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/departments
curl http://127.0.0.1:8000/api/agents
curl http://127.0.0.1:8000/api/skills
curl -X POST http://127.0.0.1:8000/api/tasks \
  -H 'Content-Type: application/json' \
  -d '{"request":"Lập kế hoạch video quảng cáo cà phê đóng chai 30 giây","provider":"local"}'
```

## 8. Run backend unit tests
From the repository root:
```bash
cd backend
source .venv/bin/activate
python3 -m unittest discover -s tests -v
```
GitHub Actions runs the same tests on pushes and pull requests to `dev`.

## 9. PostgreSQL profile (optional)
Set `DATABASE_URL` to:
`postgresql+psycopg://avco:change-this-password@localhost:5432/avco`
Then run:
```bash
docker compose --profile postgres up -d postgres
```
Use a real secret, not the example password.

## 10. AVCO Office UI

Start the backend as above, then in a second terminal:
~~~bash
cd frontend
npm install
npm start
~~~
Open http://localhost:4200. See [frontend/README.md](frontend/README.md) for full setup instructions. The 3D office requires browser WebGL; the backend task API remains synchronous in this milestone.

## API
- `GET /health`
- `GET /api/departments`
- `GET /api/agents`
- `GET /api/skills`
- `GET /api/capabilities`
- `POST /api/research/search`
- `POST /api/tasks`
- `GET /api/projects`
- `GET /api/events`
- `GET /api/projects/{project_id}/tasks`
- `GET /api/projects/{project_id}/video`

## Architecture notes
The starter uses a simple synchronous request/response execution path to prove the end-to-end flow. Before production, add durable background workflows (LangGraph checkpointing / Temporal), Redis-backed queue workers, WebSocket event streaming, migrations, auth/RBAC, sandboxed tool execution, budget enforcement, observability and backup/restore.


## 7. Live execution and deliverables

Start the Angular command center in a separate Terminal:
```bash
cd frontend
npm install
npm start
```
Open `http://localhost:4200`. During a running Project, the Live Execution Center shows the current Agent, concrete action, inputs, expected output and handoff target.

Execution APIs:
- `GET /api/operations/active` — current active Project, owner/action, progress and recent events.
- `GET /api/projects/{project_id}/execution` — persisted task chain and progress for a Project.
- `GET /api/projects/{project_id}/tasks` — Agent deliverables with action/input/output/handoff metadata.
- `GET /api/projects/{project_id}/report.md` — downloadable consolidated Markdown report, including task results, meeting minutes and Quality Gate.
- `GET /api/projects/{project_id}/video` — local MP4 artifact when Production generated one.

The command center polls the compact event/execution feed frequently and refreshes the larger catalog/dashboard less frequently. The Three.js scene visualizes persisted events: Agent avatars move while workstations remain fixed. Agent profiles share the runtime and are not independent operating-system processes.

**Current execution boundary:** `POST /api/tasks` remains synchronous. The browser can observe persisted events while the request is running, but durable background jobs, cancellation, restart recovery, WebSocket/SSE push and parallel Agent workers are future production-hardening work.
