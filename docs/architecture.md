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
