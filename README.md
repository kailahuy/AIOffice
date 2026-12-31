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
alembic upgrade head
cp .env.example .env
python3 -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
Start Redis and the background worker in separate terminals:
```bash
redis-server
cd backend
source .venv/bin/activate
arq app.worker.WorkerSettings
```

Open http://127.0.0.1:8000/docs. The API and worker must share the same `DATABASE_URL`
and `REDIS_DSN`.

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
Open http://localhost:4200 or `http://<MAC-LAN-IP>:4200`. The Angular development
server proxies backend API calls from port 4200 to the local port 8000, so LAN
devices do not need direct backend access. See [frontend/README.md](frontend/README.md)
for setup details. The 3D office requires browser WebGL; task submission uses
durable ARQ jobs while the browser polls persisted progress.

## API
- `GET /health`
- `GET /api/departments`
- `GET /api/agents`
- `GET /api/skills`
- `GET /api/capabilities`
- `POST /api/research/search`
- `POST /api/tasks`
- `POST /api/jobs` — enqueue a background workflow and return a job ID immediately
- `GET /api/jobs/{job_id}` — inspect queued, running, completed, failed or cancelled work
- `POST /api/jobs/{job_id}/cancel` — cancel queued or running work
- `POST /api/uploads` — upload one CSV/Excel/PDF/document/image/ZIP input
- `GET /api/system/status` — database, Redis and queue health
- `GET /api/projects/{project_id}/events/stream` — project SSE event stream
- `GET /api/projects`
- `GET /api/events`
- `GET /api/projects/{project_id}/tasks`
- `GET /api/projects/{project_id}/video`
- `GET /api/projects/{project_id}/report.pdf`
- `GET /api/projects/{project_id}/report.xlsx`

## Architecture notes
The browser uses ARQ + Redis background jobs through `/api/jobs`; `/api/tasks` remains
available for synchronous tooling and compatibility. The worker persists a job's
terminal result, project ID and error. Cancellation aborts the ARQ coroutine and marks
the related Project and running Task records as `CANCELLED`.

Before public production deployment, add auth/RBAC, multi-tenant isolation,
managed secrets, billing/quota enforcement, centralized telemetry and verified
remote deployment automation.

Current local-first safeguards include:

- Alembic migrations and startup compatibility checks.
- Optional Docker build sandbox with network disabled for build/test.
- Host CPU, process, file-descriptor and memory limits for generated checks.
- Deterministic install/build/test verification and bounded repair turns.
- Acceptance matrices for web/e-commerce deliverables.
- SSE project events, rate limiting, system status and local backups.
- PDF, Excel, Markdown, source ZIP and MP4 exports.

## Authentication, tenant isolation and quotas

Local mode remains backward compatible:

```env
AUTH_MODE=disabled
```

For a private team deployment, configure Bearer API keys through a secret
manager and provide the JSON configuration at runtime:

```env
AUTH_MODE=required
AUTH_API_KEYS='[{"id":"ops","key":"LONG_RANDOM_SECRET","subject":"admin","tenant_id":"company-1","role":"admin"}]'
MONTHLY_JOB_QUOTA=1000
```

For enterprise SSO, switch to OIDC:

```env
AUTH_MODE=oidc
AUTH_OIDC_ISSUER=https://identity.example/
AUTH_OIDC_AUDIENCE=avco-api
AUTH_OIDC_JWKS_URL=https://identity.example/.well-known/jwks.json
AUTH_OIDC_ALGORITHMS=RS256
AUTH_OIDC_TENANT_CLAIM=tenant_id
AUTH_OIDC_ROLE_CLAIM=role
```

OIDC mode verifies token signature, expiry, issued-at time, issuer and audience
against the configured JWKS. The tenant and role claims must be provisioned by
the identity provider. Role arrays are supported, with the highest AVCO role
(`admin`, then `member`, then `viewer`) selected deterministically.

## Fully local, zero-paid-service test stack

Start Redis, a disposable RSA/JWKS OIDC issuer, Ollama, API, ARQ worker and
Angular with one command:

```bash
./scripts/avco-local-fullstack.sh
```

The script reuses services already listening on their ports, runs migrations and
waits for API/frontend readiness. It uses:

- SQLite local database and checksum-protected local artifact storage.
- Redis local queue.
- Ollama local model.
- Local OIDC issuer with admin/member/viewer tokens.
- Local usage/quota records; no paid billing provider.

Copy the `access_token` from one of these endpoints into the task dialog:

```text
http://127.0.0.1:8081/token/admin
http://127.0.0.1:8081/token/member
http://127.0.0.1:8081/token/viewer
```

Stop the stack without deleting data:

```bash
./scripts/avco-local-fullstack-stop.sh
```

Roles:

- `viewer`: read permitted tenant-owned projects and reports.
- `member`: create/resume/cancel owned jobs and uploads.
- `admin`: tenant-wide project visibility plus audit log access.

The Angular client stores an optional key as `avco.apiKey` in browser local
storage and attaches it as `Authorization: Bearer ...`. Do not embed production
keys in source code or build-time frontend configuration. Use the optional API
key field in the task dialog for local private-team use, or replace it with an
OIDC/SAML identity provider before public SaaS deployment.

Operational endpoints:

- `GET /api/usage` — tenant/user job quota and usage records.
- `GET /api/audit` — tenant audit log, admin only.
- `GET /api/platform/billing` — local mock ledger; always reports no real charge.
- `POST /api/platform/payments/mock` — idempotent mock payment state.
- `PUT /api/platform/secrets/{name}` — encrypted local secret.
- `GET /api/platform/secrets` — secret metadata without plaintext values.
- `POST /api/platform/notifications/email/mock` — local email outbox only.

Mock adapters are deliberately explicit:

- Payment responses contain `real_charge: false`.
- Notification responses contain `real_message_sent: false`.
- Billing entries use `mode: LOCAL_MOCK`.
- Secrets are AES-encrypted through Fernet. In local mode, AVCO creates
  `backend/data/.avco-local-secret.key` with `0600`; production can provide
  `LOCAL_SECRET_MASTER_KEY` from a managed secret manager.
- No Stripe, SMTP, SMS, Vault or cloud SDK is called.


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

## Backup and restore

Create a local snapshot:

```bash
./scripts/avco-backup.sh
```

Restore by stopping API/worker, extracting the archive, and copying `avco.db` to
`backend/avco.db` plus the archived `data/` directory to `backend/data/`. Run
`alembic upgrade head` before restarting services.

**Current execution boundary:** the Angular client submits `/api/jobs` and polls its
persisted status while the ARQ worker runs the workflow. `/api/tasks` remains the
synchronous compatibility endpoint. WebSocket/SSE push, database migrations,
multi-tenant auth, sandboxed generated code execution and cross-node coordination are
still required before public production deployment. The 1.5-second event polling is a
development-friendly live update mechanism, not a hard real-time guarantee.
