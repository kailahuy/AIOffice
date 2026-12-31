# AVCO architecture decisions

1. Local-first control plane: project state, SQLite database, model routing and generated MP4 artifacts remain on the user's Mac by default.
2. Model provider abstraction: Local Ollama and optional Cloud OpenAI share one interface.
3. Agent identity is configuration-driven; 48 profiles do not require 48 processes.
4. Skills are versioned manifests with a controlled execution interface.
5. Agent prompts do not receive arbitrary shell access. Web search is exposed through a bounded Research service and returns source IDs plus untrusted snippets.
6. Research citations use stable per-task IDs (R1, R2, ...). Search snippets are discovery leads, not independent verification; source quality and factual assertions remain subject to review.
7. Video Production uses an explicit timeline and a local renderer (Pillow + imageio-ffmpeg). It creates an illustrated scene-card MP4 and optional macOS text-to-speech. It is not a diffusion-based text-to-video model.
8. Quality Gate verifies the requested duration, the MP4 render markers, file existence and minimum file size before a video-ad project can be COMPLETED.
9. This milestone remains a synchronous FastAPI workflow. Before production deployment, add durable background jobs, cancellation, auth/RBAC, migrations, rate limiting, quotas, observability, backup/restore and a permissioned external video-generation provider.
10. True photorealistic generative video remains a separate milestone; the local renderer is motion graphics plus optional macOS TTS.
17. The Angular 21 command center lives in frontend/ and uses Three.js for a browser-based 3D floor. Six department zones and Agent profiles load from the backend catalog. Agent states are inferred from persisted task events; the 3D scene is a UI representation, not 48 independent Agent processes.

11. Universal task intake: a lightweight TaskUnderstanding layer extracts advisory work intents and requested-artifact hints from the user's natural-language request. It supports multiple concurrent intents and does not lock the workflow to one vertical.
12. Dynamic capability discovery: CapabilityRegistry reads Agent and Skill manifests at runtime, ranks relevant Skills and candidate Agents, and exposes the full valid catalog to the Project Manager. Ranked candidates are hints only; the Project Manager owns final team selection and dependency planning.
13. Generic fallback planning: when the Project Manager output cannot be parsed into a valid plan, AVCO can assemble a small set of Agent/Skill pairs from ranked catalog matches, then apply the mandatory Quality Gate. Video ads keep their explicit specialist pipeline; unrelated task types do not inherit it.
14. Task preview API: POST /api/tasks/understand returns the advisory interpretation and catalog matches without invoking an LLM or executing work.
15. Capability boundary: the Skill catalog is primarily prompt/manifests executed through the shared LLM interface. A listed Skill is not proof that an external tool, runtime, credential, data source or write permission exists. Tool adapters must be separately registered, permissioned and validated before AVCO claims an external action or executable integration.
16. Execution semantics: the Project Manager produces an ordered plan, but the current runner executes Agents sequentially. Dependency-aware DAG scheduling, parallel workers, retries by node and resumable execution remain future work.
28. Durable submission boundary: `/api/jobs` persists a WorkflowJob before enqueueing it to ARQ/Redis. The ARQ worker executes the existing workflow in a separate process and records its terminal result and error independently of the browser request.
29. Job cancellation: queued or running ARQ jobs can be aborted through the API. Cancellation records a terminal `CANCELLED` state for the WorkflowJob and its active Project/Task records without auto-resuming it on restart.
30. Local deployment topology: the API, ARQ worker and Redis share the same database and Redis DSN. Docker Compose includes Redis plus separate API and worker services.
31. User inputs are uploaded before submission, hashed with SHA-256 and claimed by one Project. The worker copies inputs into the project's isolated `inputs/` directory and injects their workspace paths into Agent context.
32. Software implementation has deterministic postconditions: actual files, acceptance matrix, dependency install, build/test execution and bounded repair turns. E-commerce requests have a complete executable scaffold fallback before a model can produce a non-working shell.
33. Build scripts run under host resource limits by default or an optional Docker sandbox. Dependency installation is the only Node sandbox phase with network enabled; subsequent build/test uses network none.
34. Schema changes are versioned with Alembic. Startup keeps an idempotent compatibility path for existing local SQLite databases.
35. Reports are exportable as Markdown, PDF and Excel; project events are available through polling and SSE.


## Execution visibility and deliverable handoff

17. Every persisted task exposes its owner, user-readable action, stage, input summary, expected deliverable, handoff target, status and stored result. The Project Manager plan is normalized after Agent/Skill validation so these fields are available even when the model omits optional metadata.
18. `GET /api/operations/active` is the lightweight live snapshot for the active Project. `GET /api/projects/{id}/execution` returns the complete persisted task chain and progress for a selected Project. The event feed can be scoped with `GET /api/events?project_id={id}`.
19. The Activity Stream is an audit trail, not a substitute for the task contract. Task start/completion events include the concrete task title and the input/output/handoff metadata; meeting events record participants, speaker turns, room and minutes.
20. The Three.js Office reacts to persisted workflow events. The workstation remains fixed while the Agent avatar moves between its desk, briefing position and meeting room. The movement is a client-side visualization of backend events; it does not create independent Agent processes or change workflow execution semantics.
21. Individual Agent results are stored on task records and exposed through the Project task/execution APIs. `GET /api/projects/{id}/report.md` assembles the request, task contracts, Agent outputs, meeting minutes and Quality Gate result into a downloadable report. MP4 artifacts continue to use `GET /api/projects/{id}/video`.
22. The browser refreshes the compact active-operation snapshot and event feed frequently; the larger catalog/dashboard is refreshed less often. The 3D scene updates status markers in-place to preserve the user's camera state.
23. Current limitation: the Angular client submits durable ARQ jobs, but `/api/tasks` remains synchronous for compatibility. Dependency-aware parallel execution, database migrations, restart-safe distributed coordination, WebSocket/SSE push and multi-tenant authorization remain future production work. The 1.5-second event polling is a development-friendly live update mechanism, not a hard real-time guarantee.


24. Failure observability: an interrupted Agent retains its original task contract and receives a `TASK_FAILED` event. The Project receives a `PROJECT_FAILED` event with exception type, reason and count of completed deliverables. Completed Agent outputs are preserved; the downloadable report includes the failure context.
25. Historical delivery: the Project execution API returns persisted meeting minutes, Quality Gate result, the Project Manager synthesis output and whether a rendered MP4 still exists on disk. The UI can reopen these details after a browser refresh; MP4 download is shown only when the artifact file is present.
26. Activity visibility: the live panel shows current Agent name, department/workstation or meeting room, concrete action, input, expected output, handoff destination and plan progress. Activity Stream labels events with Agent names rather than exposing only internal codes.
27. Concurrency boundary: the current 3D office represents one shared set of 48 Agent profiles. The synchronous workflow should be treated as a single active company execution; concurrent multi-project choreography is not implemented. A process-shared durable queue/lock, restart recovery and worker orchestration are required before multi-user production use.
