# AVCO Office — Angular + Three.js

AVCO Office is the browser-based command center for the local-first AVCO backend.

## Requirements

- macOS or Linux
- Node.js 22.12+ and npm 10+
- AVCO backend running on port 8000
- WebGL enabled in the browser for the 3D office

## Start on macOS

Terminal 1 — backend (LAN-enabled development mode):

~~~bash
cd ~/Downloads/AIOffice/backend
source .venv/bin/activate
python3 -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
~~~

Terminal 2 — frontend:

~~~bash
cd ~/Downloads/AIOffice/frontend
npm install
npm start
~~~

On the Mac, open http://localhost:4200.

`npm start` enables an Angular reverse proxy for `/api` and `/health`, so the
browser uses the port 4200 origin for both local and LAN access.

## Access from another device on the same LAN

1. Connect the Mac and the other device to the same trusted Wi-Fi/LAN.
2. Find the Mac's LAN address:

~~~bash
ipconfig getifaddr en0
~~~

3. On the other device, open http://<MAC-LAN-IP>:4200, replacing the placeholder with the address from the command (for example, http://192.168.1.211:4200).

The Angular app sends API requests to the same port 4200 origin. The development
server proxies those requests internally to `127.0.0.1:8000`. For example, opening
`http://192.168.1.211:4200/api/projects` works through the Angular server without
exposing the backend port directly to the LAN.

If the connection fails, verify that the backend is available on
`http://127.0.0.1:8000/health`, restart the frontend with `npm start`, and allow
Node to accept incoming connections on the trusted private network.

**Security:** The development API does not have user authentication. Use this LAN mode only on a trusted private network. Do not expose ports 4200 or 8000 to the public Internet.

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
