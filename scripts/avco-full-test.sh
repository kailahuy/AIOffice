#!/usr/bin/env bash
set -Eeuo pipefail

log()  { printf '\n[AVCO] %s\n' "$*"; }
warn() { printf '\n[AVCO][WARN] %s\n' "$*" >&2; }
die()  { printf '\n[AVCO][ERROR] %s\n' "$*" >&2; exit 1; }

EXPECTED_VERSION="0.5.0"
API_URL="${AVCO_API_URL:-http://127.0.0.1:8000}"
OLLAMA_URL="${OLLAMA_HOST:-http://127.0.0.1:11434}"
MODEL="${AVCO_MODEL:-qwen2.5:7b}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

if [[ -n "${AVCO_REPO_DIR:-}" ]]; then
  REPO_DIR="$AVCO_REPO_DIR"
elif [[ -d "$SCRIPT_DIR/.git" ]]; then
  REPO_DIR="$SCRIPT_DIR"
elif [[ -d "$SCRIPT_DIR/../.git" ]]; then
  REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
elif [[ -d "$PWD/.git" ]]; then
  REPO_DIR="$PWD"
elif [[ -d "$HOME/Downloads/AIOffice/.git" ]]; then
  REPO_DIR="$HOME/Downloads/AIOffice"
else
  die "Không tìm thấy repository AIOffice. Đặt AVCO_REPO_DIR rồi chạy lại."
fi

BACKEND_DIR="$REPO_DIR/backend"
API_LOG="/tmp/avco-uvicorn.log"
API_PID_FILE="/tmp/avco-uvicorn.pid"
TEST_LOG="/tmp/avco-unit-tests.log"
RESULT_FILE="/tmp/avco-test-result.json"
RESEARCH_FILE="/tmp/avco-research-smoke.json"
TASKS_FILE="/tmp/avco-project-tasks.json"
OLLAMA_TAGS_FILE="/tmp/avco-ollama-tags.json"
PAYLOAD_FILE="/tmp/avco-test-payload.json"

for command_name in git curl lsof pgrep; do
  command -v "$command_name" >/dev/null 2>&1 || die "Không tìm thấy lệnh '$command_name'."
done
[[ -d "$REPO_DIR/.git" ]] || die "Không phải Git repository: $REPO_DIR"
[[ -d "$BACKEND_DIR" ]] || die "Không tìm thấy backend: $BACKEND_DIR"

ORIGIN_URL="$(git -C "$REPO_DIR" remote get-url origin 2>/dev/null || true)"
case "$ORIGIN_URL" in
  *github.com[:/]kailahuy/AIOffice*) ;;
  *) die "Remote origin không khớp kailahuy/AIOffice: $ORIGIN_URL" ;;
esac

log "AVCO Full Auto Test v$EXPECTED_VERSION"
if [[ -n "$(git -C "$REPO_DIR" status --porcelain)" ]]; then
  git -C "$REPO_DIR" status --short
  die "Có thay đổi local chưa commit. Script không tự stash hoặc xóa chúng."
fi

log "Cập nhật duy nhất nhánh dev..."
git -C "$REPO_DIR" fetch origin dev
if git -C "$REPO_DIR" show-ref --verify --quiet refs/heads/dev; then
  git -C "$REPO_DIR" switch dev
else
  git -C "$REPO_DIR" switch --track -c dev origin/dev
fi
git -C "$REPO_DIR" pull --ff-only origin dev

log "Chuẩn bị Python virtualenv..."
if [[ ! -x "$BACKEND_DIR/.venv/bin/python3" ]]; then
  command -v python3 >/dev/null 2>&1 || die "Không tìm thấy python3."
  python3 -m venv "$BACKEND_DIR/.venv"
fi
PYTHON="$BACKEND_DIR/.venv/bin/python3"

log "Cài/cập nhật dependency backend (DDGS, certifi, Pillow, imageio-ffmpeg)..."
(
  cd "$BACKEND_DIR"
  "$PYTHON" -m pip install --disable-pip-version-check -r requirements.txt
)

log "Compile backend và chạy toàn bộ unit tests..."
(
  cd "$BACKEND_DIR"
  "$PYTHON" -m compileall -q app
  "$PYTHON" -m unittest discover -s tests -v
) 2>&1 | tee "$TEST_LOG"
log "Unit tests PASS. Log: $TEST_LOG"

log "Kiểm tra Ollama tại $OLLAMA_URL..."
curl -fsS --max-time 8 "$OLLAMA_URL/api/tags" -o "$OLLAMA_TAGS_FILE" \
  || die "Ollama chưa phản hồi. Hãy mở Ollama rồi chạy lại."
MODEL_PRESENT="$("$PYTHON" - "$OLLAMA_TAGS_FILE" "$MODEL" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as stream:
    payload = json.load(stream)
wanted = sys.argv[2]
names = [item.get("name", "") for item in payload.get("models", [])]
print("yes" if any(name == wanted or name.startswith(wanted + "-") for name in names) else "no")
PY
)"
[[ "$MODEL_PRESENT" == "yes" ]] || die "Không tìm thấy model $MODEL. Kiểm tra 'ollama list'."
log "Ollama và model $MODEL sẵn sàng."

if [[ "$API_URL" == "http://127.0.0.1:8000" || "$API_URL" == "http://localhost:8000" ]]; then
  # The API version stays stable across source commits. Restart our own local
  # Uvicorn process on every full test so the server always loads the freshly
  # pulled dev code; never stop a listener owned by another working directory.
  listener_pids="$(lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "$listener_pids" ]]; then
    log "Khởi động lại API local để nạp mã dev mới..."
    for pid in $listener_pids; do
      process_cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
      [[ "$process_cwd" == "$BACKEND_DIR" ]] || die "Port 8000 do PID $pid từ '$process_cwd' sử dụng. Không tự ý tắt."
    done

    uvicorn_pids="$(pgrep -f 'uvicorn app.main:app' 2>/dev/null || true)"
    stopped_own_server="no"
    for pid in $uvicorn_pids; do
      process_cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
      if [[ "$process_cwd" == "$BACKEND_DIR" ]]; then
        kill "$pid" 2>/dev/null || true
        stopped_own_server="yes"
      fi
    done
    [[ "$stopped_own_server" == "yes" ]] || die "Port 8000 thuộc backend nhưng không xác định được tiến trình Uvicorn của AIOffice."
    for attempt in {1..15}; do
      remaining="$(lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null || true)"
      [[ -z "$remaining" ]] && break
      sleep 1
    done
    remaining="$(lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null || true)"
    [[ -z "$remaining" ]] || die "Không giải phóng được port 8000 sau khi dừng API cũ."
  fi

  health_version="$(curl -sS --max-time 3 "$API_URL/health" 2>/dev/null | "$PYTHON" -c 'import json,sys; print(json.load(sys.stdin).get("version",""))' 2>/dev/null || true)"
  if [[ "$health_version" != "$EXPECTED_VERSION" ]]; then
    listener_pids="$(lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null || true)"
    if [[ -n "$listener_pids" ]]; then
      log "Xác minh tiến trình cũ trên port 8000..."
      for pid in $listener_pids; do
        process_cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
        [[ "$process_cwd" == "$BACKEND_DIR" ]] || die "Port 8000 do PID $pid từ '$process_cwd' sử dụng. Không tự ý tắt."
      done
      uvicorn_pids="$(pgrep -f 'uvicorn app.main:app' 2>/dev/null || true)"
      for pid in $uvicorn_pids; do
        process_cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
        if [[ "$process_cwd" == "$BACKEND_DIR" ]]; then kill "$pid" 2>/dev/null || true; fi
      done
      for attempt in {1..10}; do
        remaining="$(lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null || true)"
        [[ -z "$remaining" ]] && break
        sleep 1
      done
      remaining="$(lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null || true)"
      if [[ -n "$remaining" ]]; then
        for pid in $remaining; do
          process_cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
          [[ "$process_cwd" == "$BACKEND_DIR" ]] || die "Port 8000 còn bị tiến trình không xác định chiếm."
          kill "$pid" 2>/dev/null || true
        done
        sleep 2
      fi
    fi
    remaining="$(lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null || true)"
    [[ -z "$remaining" ]] || die "Không giải phóng được port 8000."
    log "Khởi động API v$EXPECTED_VERSION..."
    (
      cd "$BACKEND_DIR"
      nohup "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 \
        > "$API_LOG" 2>&1 < /dev/null &
      echo $! > "$API_PID_FILE"
    )
  fi
else
  log "API_URL tùy chỉnh: không tự khởi động/tắt server tại URL này."
fi

log "Chờ API v$EXPECTED_VERSION..."
api_ready="no"
for attempt in {1..60}; do
  health_version="$(curl -sS --max-time 2 "$API_URL/health" 2>/dev/null | "$PYTHON" -c 'import json,sys; print(json.load(sys.stdin).get("version",""))' 2>/dev/null || true)"
  if [[ "$health_version" == "$EXPECTED_VERSION" ]]; then api_ready="yes"; break; fi
  sleep 1
done
if [[ "$api_ready" != "yes" ]]; then
  tail -n 100 "$API_LOG" 2>/dev/null || true
  die "API chưa lên đúng version $EXPECTED_VERSION. Log: $API_LOG"
fi
log "API OK: $health_version"

log "Smoke test Universal Task Understanding..."
"$PYTHON" - "$API_URL" <<'PY'
import json
import sys
import urllib.error
import urllib.request

api_url = sys.argv[1].rstrip("/")
cases = [
    {
        "name": "website",
        "request": "Tạo website bán hàng có đăng nhập và quản lý đơn hàng.",
        "expected_primary": "software_development",
    },
    {
        "name": "household_finance",
        "request": "Phân tích chi tiêu gia đình trong 12 tháng và đề xuất ngân sách.",
        "expected_primary": "financial_analysis",
    },
    {
        "name": "multi_domain",
        "request": "Tạo website quản lý chi tiêu gia đình và dashboard thống kê.",
        "expected_scope": "multi_domain",
        "required_intents": ["software_development", "financial_analysis", "data_analysis"],
    },
    {
        "name": "creative_video",
        "request": "Tạo video quảng cáo sản phẩm theo phong cách điện ảnh.",
        "expected_primary": "creative_media",
    },
    {
        "name": "general_request",
        "request": "Hãy giúp tôi giải quyết việc này.",
        "expected_primary": "general",
    },
]

for case in cases:
    body = json.dumps({"request": case["request"]}).encode("utf-8")
    request = urllib.request.Request(
        api_url + "/api/tasks/understand",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.load(response)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise SystemExit(f"Task understanding request '{case['name']}' failed: {exc}")

    understanding = result.get("task_understanding") or {}
    actual_primary = understanding.get("primary_intent")
    actual_scope = understanding.get("scope")
    detected = set(understanding.get("detected_intents") or [])
    if "expected_primary" in case and actual_primary != case["expected_primary"]:
        raise SystemExit(
            f"{case['name']}: expected primary {case['expected_primary']}, got {actual_primary}"
        )
    if "expected_scope" in case and actual_scope != case["expected_scope"]:
        raise SystemExit(
            f"{case['name']}: expected scope {case['expected_scope']}, got {actual_scope}"
        )
    missing = set(case.get("required_intents", [])) - detected
    if missing:
        raise SystemExit(f"{case['name']}: missing detected intents {sorted(missing)}")

    snapshot = result.get("capability_snapshot") or {}
    if not snapshot.get("agent_count") or not snapshot.get("skill_count"):
        raise SystemExit(f"{case['name']}: capability catalog is empty")
    print(
        f"  PASS {case['name']}: primary={actual_primary}, "
        f"scope={actual_scope}, agents={snapshot.get('agent_count')}, "
        f"skills={snapshot.get('skill_count')}"
    )
PY

log "Kiểm tra integration capability..."
curl -fsS --max-time 10 "$API_URL/api/capabilities" -o /tmp/avco-capabilities.json \
  || die "Không đọc được /api/capabilities."
"$PYTHON" - /tmp/avco-capabilities.json <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
web = data.get("web_research", {}).get("available")
video = data.get("local_video_render", {}).get("available")
print(f"  Web research dependency: {web}")
print(f"  Local MP4 renderer     : {video}")
if web is not True or video is not True:
    raise SystemExit("Required integration dependency is unavailable.")
PY

log "Smoke test tìm kiếm web..."
RESEARCH_HTTP="$(
  curl -sS --max-time 90 -X POST "$API_URL/api/research/search" \
    -H 'Content-Type: application/json' \
    -o "$RESEARCH_FILE" -w '%{http_code}' \
    -d '{"query":"bottled coffee market Vietnam product information","max_results":4,"kind":"text"}' || true
)"
if [[ "$RESEARCH_HTTP" == "200" ]]; then
  "$PYTHON" - "$RESEARCH_FILE" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"  Search status : {data.get('status')}")
print(f"  Search engine : {data.get('search_provider')}")
print(f"  Sources found : {data.get('result_count', 0)}")
for source in (data.get("items") or [])[:3]:
    print(f"  - [{source.get('source_id')}] {source.get('title')} — {source.get('url')}")
if data.get("status") != "ok" or not data.get("result_count"):
    print("  WARNING: No research sources. Research must mark related facts NEEDS_EVIDENCE.")
for error in (data.get("provider_errors") or [])[:2]:
    print(f"  Provider note: {error}")
PY
else
  warn "Search provider trả HTTP $RESEARCH_HTTP. Research sẽ phải gắn NEEDS_EVIDENCE nếu không có nguồn."
fi

RESEARCH_OK="no"
RESEARCH_SOURCE_COUNT="0"
if [[ "$RESEARCH_HTTP" == "200" ]]; then
  RESEARCH_SUMMARY="$("$PYTHON" - "$RESEARCH_FILE" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
ok = data.get("status") == "ok" and int(data.get("result_count") or 0) > 0
print(("yes" if ok else "no") + "|" + str(int(data.get("result_count") or 0)))
PY
)"
  RESEARCH_OK="${RESEARCH_SUMMARY%%|*}"
  RESEARCH_SOURCE_COUNT="${RESEARCH_SUMMARY#*|}"
fi

log "Tạo project kiểm thử video-ad 30 giây..."
"$PYTHON" - "$PAYLOAD_FILE" <<'PY'
import json, sys
request = (
    "RESEARCH_QUERY: bottled coffee product category sources Vietnam\n"
    "Tạo video quảng cáo cà phê đóng chai dài chính xác 30 giây và tạo file MP4 thực tế. "
    "Research tìm kiếm web, lập research brief và trích dẫn nguồn [R1], [R2] nếu có; "
    "snippet không đủ chứng minh thì đánh dấu NEEDS_EVIDENCE, không bịa dữ liệu. "
    "Với test này, thông tin public-facing chỉ được nêu sự thật người dùng đã cung cấp: đây là cà phê đóng chai. "
    "Không đưa market size, market share, dự báo tăng trưởng, consumer trend, sức khỏe, dinh dưỡng, thành phần "
    "hoặc lợi ích sản phẩm vào script, VO, on-screen text, visual hay CTA nếu chưa có nguồn trực tiếp xác minh. "
    "Các chủ đề chưa xác minh chỉ được ghi trong research brief nội bộ dưới dạng NEEDS_EVIDENCE và phải loại khỏi quảng cáo. "
    "Marketing xuất chiến lược gồm objective, audience, insight, positioning, key message, "
    "CTA, channel plan và claim ledger; ý tưởng chưa có nguồn phải là ASSUMPTION hoặc PROPOSED. "
    "Creative xuất kịch bản và storyboard từng cảnh, có time range, visual, camera, "
    "voice-over cho từng cảnh, on-screen text và audio cue. Lời thoại phải có tối thiểu "
    "75 từ/âm tiết cho video 30 giây, nói tự nhiên và phủ ít nhất 65% thời lượng. "
    "Production tạo timeline liên tục đúng 30 giây, "
    "sau đó dựng MP4 từ các scene card local; không tuyên bố đây là footage AI photorealistic. "
    "Chỉ biết sản phẩm là cà phê đóng chai. Không được tự khẳng định cà phê premium, organic, finest beans, "
    "tốt cho sức khỏe, hương vị vượt trội, tiện lợi, hoàn hảo, chất lượng cao hoặc được khách hàng tin dùng. "
    "Không dùng các cụm perfect blend, premium design, superior quality hoặc convenience and quality "
    "trong lời thoại, voice-over hay chữ trên màn hình. Tuyên bố cần bằng chứng phải tách khỏi "
    "nội dung public-facing và đánh dấu NEEDS_EVIDENCE. Quality kiểm tra claim, timeline và "
    "file MP4 đã render. Chỉ PASS khi không có claim sai và MP4 tồn tại đúng 30 giây."
)
json.dump({"request": request, "provider": "local", "title": "AVCO Full Integration Test"},
          open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False)
PY

log "Chạy Multi-Agent workflow bằng Ollama local..."
HTTP_CODE="$(
  curl -sS --max-time 3600 -X POST "$API_URL/api/tasks" \
    -H 'Content-Type: application/json' \
    -o "$RESULT_FILE" -w '%{http_code}' -d @"$PAYLOAD_FILE" || true
)"
if [[ "$HTTP_CODE" != "200" ]]; then
  printf '\nHTTP STATUS: %s\n' "$HTTP_CODE"
  cat "$RESULT_FILE" 2>/dev/null || true
  tail -n 80 "$API_LOG" 2>/dev/null || true
  die "Workflow request thất bại. Response: $RESULT_FILE"
fi

"$PYTHON" - "$RESULT_FILE" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
gate = data.get("quality_gate") or {}
artifact = data.get("video_artifact") or {}
print("\n========== AVCO FULL TEST RESULT ==========")
print("Project ID :", data.get("project_id"))
print("Project    :", data.get("status"))
print("QA Gate    :", gate.get("status"))
print("Approved   :", gate.get("approved"))
print("Duration   :", gate.get("expected_duration_seconds"))
print("QA decision:", gate.get("qa_decision"))
print("Blockers   :", len(gate.get("blocking_issues") or []))
for i, issue in enumerate(gate.get("blocking_issues") or [], 1):
    print(f"  {i}. {issue}")
print("Video render:", artifact.get("status"))
print("Video error :", artifact.get("error"))
print("Video file  :", artifact.get("file_name"))
print("Video size  :", artifact.get("size_bytes"))
print("Audio mode  :", artifact.get("audio_mode"))
print("Audio check :", artifact.get("audio_validation_status"))
print("Preflight   :", artifact.get("audio_preflight_status"))
print("Preflight % :", artifact.get("audio_preflight_coverage"))
print("VO repairs  :", artifact.get("audio_repair_attempts"))
print("Speech time :", artifact.get("narration_duration_seconds"))
print("Speech cover:", artifact.get("narration_coverage"))
print("Speech ends :", artifact.get("narration_end_seconds"))
print("VO segments :", artifact.get("narration_segment_count"))
print("Scene rows  :", artifact.get("scene_timeline_validation_status"))
print("Timeline fix:", artifact.get("scene_timeline_normalization_status"))
print("Audio note  :", artifact.get("audio_validation_note"))
print("Visual theme:", artifact.get("visual_theme"))
print("Video URL   :", artifact.get("url"))
print("Agent tasks:")
for task in data.get("tasks") or []:
    print(f"  - {task.get('agent_code')}: {task.get('status')} — {task.get('title')}")
print("==========================================")
if not data.get("project_id"):
    raise SystemExit("Response thiếu project_id.")
PY

PROJECT_ID="$("$PYTHON" - "$RESULT_FILE" <<'PY'
import json,sys
print(json.load(open(sys.argv[1], encoding="utf-8")).get("project_id") or "")
PY
)"
VIDEO_STATUS="$("$PYTHON" - "$RESULT_FILE" <<'PY'
import json,sys
print((json.load(open(sys.argv[1], encoding="utf-8")).get("video_artifact") or {}).get("status",""))
PY
)"
VIDEO_URL="$("$PYTHON" - "$RESULT_FILE" <<'PY'
import json,sys
print((json.load(open(sys.argv[1], encoding="utf-8")).get("video_artifact") or {}).get("url",""))
PY
)"
GATE_APPROVED="$("$PYTHON" - "$RESULT_FILE" <<'PY'
import json,sys
print("yes" if (json.load(open(sys.argv[1], encoding="utf-8")).get("quality_gate") or {}).get("approved") is True else "no")
PY
)"

DOWNLOAD_FILE=""
if [[ "$VIDEO_STATUS" == "COMPLETED" && -n "$VIDEO_URL" ]]; then
  DOWNLOAD_FILE="$HOME/Downloads/AVCO_Project_$PROJECT_ID.mp4"
  log "Tải MP4 về $DOWNLOAD_FILE..."
  curl -fsSL --max-time 180 "$API_URL$VIDEO_URL" -o "$DOWNLOAD_FILE" \
    || die "Không tải được MP4 từ API."
  "$PYTHON" - "$DOWNLOAD_FILE" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
data = path.read_bytes()
if len(data) < 10_000 or data[4:8] != b"ftyp":
    raise SystemExit("File tải về không phải MP4 hợp lệ hoặc quá nhỏ.")
print(f"  MP4 valid : {path}")
print(f"  Size      : {len(data):,} bytes")
PY
else
  warn "Production chưa tạo được MP4; xem video_artifact và blockers trong $RESULT_FILE."
fi

log "Lưu task history..."
curl -fsS --max-time 20 "$API_URL/api/projects/$PROJECT_ID/tasks" -o "$TASKS_FILE" \
  || warn "Không lấy được task history."

if [[ "$GATE_APPROVED" != "yes" || "$VIDEO_STATUS" != "COMPLETED" ]]; then
  log "Workflow đã chạy nhưng Quality Gate chưa APPROVED hoặc MP4 chưa hoàn tất."
  log "JSON: $RESULT_FILE | Tasks: $TASKS_FILE | Tests: $TEST_LOG | API log: $API_LOG"
  exit 2
fi

if [[ "$RESEARCH_OK" != "yes" ]]; then
  log "WORKFLOW APPROVED và MP4 đã tải xuống, nhưng Research KHÔNG có nguồn thực tế."
  log "Project chỉ được duyệt trên các deliverable không dùng claim chưa xác minh; cần sửa mạng/CA trước khi coi Research hoàn tất."
  log "Research status: unavailable | Sources: $RESEARCH_SOURCE_COUNT | Details: $RESEARCH_FILE"
  log "Video: $DOWNLOAD_FILE | JSON: $RESULT_FILE"
  exit 3
fi

log "THÀNH CÔNG: Unit tests PASS, Research tìm được $RESEARCH_SOURCE_COUNT nguồn, Multi-Agent APPROVED và MP4 đã tải xuống."
log "Video: $DOWNLOAD_FILE"
log "JSON: $RESULT_FILE"
