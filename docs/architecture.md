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
10. The Angular 3D Office UI and true photorealistic generative video are separate milestones; neither is silently claimed as implemented by this backend.
