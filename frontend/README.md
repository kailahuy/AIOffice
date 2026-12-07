# AVCO Office — Angular + Three.js

AVCO Office is the browser-based command center for the local-first AVCO backend.

## Requirements

- macOS or Linux
- Node.js 22.12+ and npm 10+
- AVCO backend running at http://127.0.0.1:8000
- WebGL enabled in the browser for the 3D office

## Start on macOS

Terminal 1 — backend:

~~~bash
cd ~/Downloads/AIOffice/backend
source .venv/bin/activate
python3 -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
~~~

Terminal 2 — frontend:

~~~bash
cd ~/Downloads/AIOffice/frontend
npm install
npm start
~~~

Open http://localhost:4200.

## Included in this milestone

- Three.js 3D office with six department zones and clickable Agent workstations.
- Live Agent, department, Skill, project and event data from the existing FastAPI API.
- Agent and Skill directories with search.
- Project list and persisted task history.
- Task submission through the existing hybrid / local / cloud model routing.
- MP4 endpoint link after a video project has rendered successfully.
- Responsive dark command-center UI.

## Accurate runtime boundaries

The 48 Agent profiles share the existing backend Agent Runtime; they are not 48 separate operating-system processes. Agent presence is inferred from persisted task events. The current tasks API request is synchronous and runs the workflow sequentially; the browser displays a running state while it waits for the HTTP response. Durable queue workers, cancellation, WebSocket event streaming, user authentication / roles and permissioned external tools are separate backend milestones.

The 3D view is an interactive representation of the registered teams and Agent profiles. It is not a physics simulation or independent autonomous process per avatar.