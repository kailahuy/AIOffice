from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


class VideoRenderer:
    """Render a real MP4 locally using generated motion-graphic scene cards.

    This is a deterministic local renderer, not a text-to-video diffusion model.
    It creates original graphic frames, optional macOS text-to-speech narration,
    and muxes them into an H.264/AAC MP4 with the FFmpeg binary bundled by
    imageio-ffmpeg.
    """

    WIDTH = 1280
    HEIGHT = 720
    FPS = 24

    def __init__(self, output_dir: str | Path):
        self.output_dir = Path(output_dir).expanduser().resolve()

    @staticmethod
    def _to_seconds(token: str) -> float:
        if ":" in token:
            minutes, seconds = token.split(":", 1)
            return int(minutes) * 60 + float(seconds)
        return float(token)

    @classmethod
    def parse_duration(cls, text: str) -> int | None:
        value = str(text or "").lower()
        match = re.search(
            r"total_duration_seconds\s*[:=]\s*(\d+(?:\.\d+)?)",
            value,
        )
        if match:
            return int(float(match.group(1)))
        match = re.search(
            r"(?:video|clip|tvc)\s+(?:dài|lasts?|runs?)\s*(\d+)\s*(?:seconds?|secs?|sec|s|giây)\b",
            value,
        )
        if match:
            return int(match.group(1))
        match = re.search(r"(\d+)\s*(?:seconds?|secs?|sec|s|giây)\b", value)
        return int(match.group(1)) if match else None

    @classmethod
    def build_scenes(
        cls,
        request: str,
        creative_script: str,
        production_timeline: str,
    ) -> tuple[int, list[dict[str, Any]]]:
        duration = cls.parse_duration(request) or cls.parse_duration(production_timeline)
        if not duration or duration < 1 or duration > 600:
            raise ValueError("A valid requested video duration (1–600 seconds) is required")

        range_pattern = re.compile(
            r"(?P<start>\d{1,3}:\d{2}|\d+(?:\.\d+)?)"
            r"\s*(?:seconds?|secs?|sec|s|giây)?\s*[-–—]\s*"
            r"(?P<end>\d{1,3}:\d{2}|\d+(?:\.\d+)?)"
            r"\s*(?:seconds?|secs?|sec|s|giây)?",
            re.IGNORECASE,
        )
        raw = []
        for line in str(production_timeline or "").splitlines():
            if "TOTAL_DURATION_SECONDS" in line.upper():
                continue
            match = range_pattern.search(line)
            if not match:
                continue
            start = cls._to_seconds(match.group("start"))
            end = cls._to_seconds(match.group("end"))
            label = range_pattern.sub("", line).strip(" \t-–—:|.")
            if end > start:
                raw.append({"start": start, "end": end, "label": label[:220]})

        inclusive = False
        if len(raw) >= 2:
            exclusive_ok = all(
                abs(raw[i]["start"] - raw[i - 1]["end"]) <= 0.01
                for i in range(1, len(raw))
            )
            inclusive_ok = all(
                abs(raw[i]["start"] - raw[i - 1]["end"] - 1.0) <= 0.01
                for i in range(1, len(raw))
            )
            inclusive = inclusive_ok and not exclusive_ok

        valid_ranges = bool(raw) and abs(raw[0]["start"]) <= 0.01
        if valid_ranges:
            cursor = 0.0
            intervals = []
            for item in raw:
                start = item["start"]
                end = item["end"] + (1.0 if inclusive else 0.0)
                if abs(start - cursor) > 0.01 or end <= start:
                    valid_ranges = False
                    break
                intervals.append((start, end, item["label"]))
                cursor = end
            if valid_ranges and abs(cursor - duration) > 0.01:
                valid_ranges = False
        else:
            intervals = []

        if not valid_ranges:
            source_lines = [
                re.sub(r"^\s*(?:[-*#]|\d+[.)])\s*", "", line).strip()
                for line in str(creative_script or "").splitlines()
                if line.strip()
            ]
            source_lines = [
                line for line in source_lines
                if not re.search(r"^(?:TOTAL_DURATION_SECONDS|TỔNG THỜI LƯỢNG)", line, re.I)
            ]
            if not source_lines:
                source_lines = [
                    "Product close-up",
                    "Opening the bottle",
                    "Pouring the coffee",
                    "Enjoying the moment",
                    "Closing product frame",
                ]
            count = min(6, max(1, min(len(source_lines), duration)))
            base, remainder = divmod(duration, count)
            intervals = []
            cursor = 0
            for index in range(count):
                seconds = base + (1 if index < remainder else 0)
                intervals.append((
                    cursor,
                    cursor + seconds,
                    source_lines[index % len(source_lines)][:220],
                ))
                cursor += seconds

        scenes = []
        for index, (start, end, label) in enumerate(intervals, start=1):
            scenes.append({
                "index": index,
                "start_seconds": round(start, 2),
                "end_seconds": round(end, 2),
                "duration_seconds": round(end - start, 2),
                "label": label or f"Scene {index}",
            })
        return duration, scenes

    @staticmethod
    def _font(size: int, bold: bool = False):
        candidates = (
            ("/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf"),
            ("/System/Library/Fonts/Helvetica.ttc"),
            ("/Library/Fonts/Arial.ttf"),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        )
        for candidate in candidates:
            if Path(candidate).exists():
                try:
                    return ImageFont.truetype(candidate, size=size)
                except OSError:
                    pass
        return ImageFont.load_default()

    @staticmethod
    def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
        words = str(text or "").split()
        lines = []
        current = ""
        for word in words:
            trial = f"{current} {word}".strip()
            if current and draw.textlength(trial, font=font) > max_width:
                lines.append(current)
                current = word
            else:
                current = trial
        if current:
            lines.append(current)
        return lines or [""]

    @classmethod
    def _draw_scene(
        cls,
        path: Path,
        project_title: str,
        scene: dict[str, Any],
        total_scenes: int,
        duration: int,
    ) -> None:
        image = Image.new("RGB", (cls.WIDTH, cls.HEIGHT))
        draw = ImageDraw.Draw(image)

        # Dark coffee-toned vertical gradient.
        top = (17, 20, 25)
        bottom = (62, 37, 28)
        for y in range(cls.HEIGHT):
            ratio = y / max(1, cls.HEIGHT - 1)
            color = tuple(int(top[i] * (1 - ratio) + bottom[i] * ratio) for i in range(3))
            draw.line((0, y, cls.WIDTH, y), fill=color)

        # Abstract coffee-ring graphic and a simple original bottle illustration.
        draw.ellipse((770, 90, 1210, 530), outline=(133, 91, 57), width=4)
        draw.ellipse((820, 140, 1160, 480), outline=(92, 59, 43), width=2)
        draw.rounded_rectangle((910, 190, 1080, 565), radius=34, fill=(32, 26, 24), outline=(196, 155, 105), width=4)
        draw.rounded_rectangle((950, 145, 1040, 220), radius=12, fill=(188, 145, 89), outline=(230, 199, 145), width=3)
        draw.rounded_rectangle((928, 330, 1062, 470), radius=14, fill=(92, 52, 33), outline=(211, 178, 128), width=2)
        draw.text((995, 399), "COFFEE", fill=(250, 235, 207), font=cls._font(17, True), anchor="mm")

        draw.text((76, 54), "AVCO STUDIO  /  LOCAL VIDEO RENDER", fill=(210, 178, 140), font=cls._font(18, True))
        draw.text((76, 95), project_title[:56], fill=(249, 243, 233), font=cls._font(30, True))

        scene_font = cls._font(22, True)
        draw.text((76, 245), f"SCENE {scene['index']:02d} / {total_scenes:02d}", fill=(220, 173, 111), font=scene_font)

        label = str(scene.get("label") or "Bottled coffee")
        lines = cls._wrap(draw, label, cls._font(34, True), 720)
        y = 300
        for line in lines[:4]:
            draw.text((76, y), line, fill=(255, 250, 239), font=cls._font(34, True))
            y += 48

        start = int(scene["start_seconds"])
        end = int(scene["end_seconds"])
        draw.text(
            (76, 575),
            f"{start:02d}s  —  {end:02d}s",
            fill=(220, 173, 111),
            font=cls._font(20, True),
        )

        # Timeline progress.
        draw.rounded_rectangle((76, 635, 1204, 649), radius=7, fill=(79, 67, 59))
        progress = max(0.0, min(1.0, float(scene["end_seconds"]) / duration))
        draw.rounded_rectangle((76, 635, 76 + int(1128 * progress), 649), radius=7, fill=(218, 163, 93))
        image.save(path, format="PNG", optimize=True)

    @staticmethod
    def _extract_narration(creative_script: str, scenes: list[dict[str, Any]]) -> str:
        text = str(creative_script or "")
        utterances = []
        marker = re.compile(
            r"(?:voice[\s-]?over|voiceover|\bVO\b|lời thoại|thuyết minh|narration|dialogue)\s*[:：]\s*(.+)",
            re.IGNORECASE,
        )
        for line in text.splitlines():
            match = marker.search(line)
            if match:
                utterances.append(match.group(1).strip(" \t\"“”'"))
        if utterances:
            return " ".join(utterances)[:1800]

        # If the Creative Agent did not mark spoken lines, narrate scene descriptions.
        fallback = [str(scene["label"]) for scene in scenes if scene.get("label")]
        return ". ".join(fallback)[:1200]

    def render_project(
        self,
        project_id: int | str,
        request: str,
        creative_script: str,
        production_timeline: str,
    ) -> dict[str, Any]:
        duration, scenes = self.build_scenes(request, creative_script, production_timeline)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"project_{int(project_id)}.mp4"
        output_path = (self.output_dir / filename).resolve()
        if self.output_dir not in output_path.parents:
            raise ValueError("Invalid video output path")

        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as exc:
            raise RuntimeError(
                "FFmpeg runtime is unavailable. Install requirements from backend/requirements.txt."
            ) from exc

        with tempfile.TemporaryDirectory(prefix=f"avco-video-{project_id}-") as temp_dir:
            temp = Path(temp_dir)
            image_paths = []
            project_title = "BOTTLED COFFEE  /  30s FILM"
            for scene in scenes:
                image_path = temp / f"scene_{scene['index']:02d}.png"
                self._draw_scene(
                    image_path,
                    project_title,
                    scene,
                    len(scenes),
                    duration,
                )
                image_paths.append(image_path)

            concat_file = temp / "frames.txt"
            lines = []
            for image_path, scene in zip(image_paths, scenes):
                escaped = str(image_path).replace("'", r"'\''")
                lines.append(f"file '{escaped}'")
                lines.append(f"duration {float(scene['duration_seconds']):.3f}")
            # concat demuxer requires the last file to be repeated to honor its duration.
            last_escaped = str(image_paths[-1]).replace("'", r"'\''")
            lines.append(f"file '{last_escaped}'")
            concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

            narration_text = self._extract_narration(creative_script, scenes)
            audio_path = None
            audio_mode = "silent_track"
            say_binary = shutil.which("say")
            if say_binary and narration_text.strip():
                audio_path = temp / "narration.aiff"
                voice = os.getenv("AVCO_TTS_VOICE", "").strip()
                command = [say_binary, "-o", str(audio_path)]
                if voice:
                    command.extend(["-v", voice])
                command.append(narration_text)
                try:
                    subprocess.run(
                        command,
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=max(60, duration * 3),
                    )
                    if audio_path.exists() and audio_path.stat().st_size > 1000:
                        audio_mode = "macos_say"
                    else:
                        audio_path = None
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    audio_path = None

            command = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_file),
            ]
            if audio_path:
                command.extend(["-i", str(audio_path)])
            else:
                command.extend([
                    "-f", "lavfi", "-i",
                    f"anullsrc=r=48000:cl=stereo:d={duration}",
                ])
            command.extend([
                "-map", "0:v:0", "-map", "1:a:0",
                "-vf", f"fps={self.FPS},format=yuv420p",
                "-t", str(duration),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                str(output_path),
            ])
            try:
                subprocess.run(
                    command,
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=max(180, duration * 20),
                )
            except subprocess.CalledProcessError as exc:
                message = (exc.stderr or exc.stdout or str(exc))[-2500:]
                raise RuntimeError(f"FFmpeg render failed: {message}") from exc
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("FFmpeg render timed out") from exc

        size_bytes = output_path.stat().st_size if output_path.exists() else 0
        if size_bytes < 10_000:
            raise RuntimeError("Rendered MP4 is missing or unexpectedly small")

        return {
            "status": "COMPLETED",
            "file_name": filename,
            "duration_seconds": duration,
            "width": self.WIDTH,
            "height": self.HEIGHT,
            "fps": self.FPS,
            "scene_count": len(scenes),
            "size_bytes": size_bytes,
            "audio_mode": audio_mode,
            "render_engine": "Pillow + FFmpeg (local motion graphics)",
            "video_generation_type": "motion_graphics_not_diffusion_text_to_video",
            "scenes": scenes,
        }
