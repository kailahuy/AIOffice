# AVCO architecture decisions

1. Local-first control plane: configuration, task state and permissions remain on the user's machine/server.
2. Model provider abstraction: Local Ollama and Cloud OpenAI share one interface.
3. Agent identity is configuration-driven; 48 profiles do not require 48 processes.
4. Skills are versioned manifests with a controlled execution interface.
5. No arbitrary shell, filesystem or network tool access is granted to an Agent.
6. First milestone proves one end-to-end task. Durable asynchronous orchestration and 3D visualization follow.
