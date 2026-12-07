from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import warnings
import wave
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


class VideoRenderer:
    """Render category-neutral motion-graphic MP4s with measured narration.

    This renderer creates original illustrated scene cards, optional macOS
    text-to-speech narration, and a full-length AAC audio stream. It is not a
    photorealistic text-to-video model.
    """

    WIDTH = 1280
    HEIGHT = 720
    FPS = 24
    MIN_NARRATION_COVERAGE = 0.55
    TARGET_NARRATION_WORDS_PER_SECOND = 2.5
    MAX_TTS_RATE = 260
    MAX_TTS_RATE_ADJUSTMENTS = 3
    TTS_OVERFLOW_TOLERANCE_SECONDS = 0.35
    TTS_FIT_MARGIN_SECONDS = 0.15

    THEMES = {
        "property": ("REAL ESTATE", (22, 34, 43), (48, 76, 82), (214, 185, 133)),
        "food": ("FOOD & HOSPITALITY", (42, 25, 22), (91, 53, 36), (238, 178, 112)),
        "beauty": ("BEAUTY & PERSONAL CARE", (49, 32, 47), (105, 67, 87), (231, 180, 197)),
        "technology": ("TECHNOLOGY", (19, 31, 51), (40, 69, 106), (116, 190, 221)),
        "business": ("BUSINESS", (25, 32, 39), (59, 70, 83), (190, 205, 214)),
        "general": ("AVCO STUDIO", (25, 30, 39), (59, 55, 67), (205, 174, 132)),
    }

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
            # Ignore incidental time ranges in notes/headings. Only actual scene
            # rows or explicit TIME_RANGE fields are part of the render timeline.
            if not re.search(
                r"\b(?:scene|shot)\s*\d+|cảnh\s*\d+|\bTIME_RANGE\s*[:=]",
                line,
                re.IGNORECASE,
            ):
                continue
            match = range_pattern.search(line)
            if not match:
                continue
            start = cls._to_seconds(match.group("start"))
            end = cls._to_seconds(match.group("end"))
            label = range_pattern.sub("", line).strip(" \t-–—:|.")
            label = re.sub(
                r"^(?:scene|cảnh|shot)\s*\d+\s*[:.-]?\s*",
                "",
                label,
                flags=re.IGNORECASE,
            )
            label = re.sub(
                r"^(?:visual/action|visual|hình ảnh|mô tả hình ảnh)\s*[:：]\s*",
                "",
                label,
                flags=re.IGNORECASE,
            )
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
                if not re.search(
                    r"^(?:TOTAL_DURATION_SECONDS|TỔNG THỜI LƯỢNG|VOICE[_ -]?OVER|VO)\s*[:：]",
                    line,
                    re.I,
                )
            ]
            if not source_lines:
                source_lines = [
                    "Opening and introduce the subject",
                    "Show the main product or service",
                    "Explain the key idea",
                    "Show the customer experience",
                    "Close with the next step",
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
    def _narration_required(request: str) -> bool:
        value = str(request or "")
        explicit_silent = re.search(
            r"(?im)^\s*(?:AUDIO_MODE|VOICE_MODE)\s*[:=]\s*(?:silent|none|off)\s*$",
            value,
        )
        no_voice = re.search(
            r"\b(?:no narration|without narration|without voice[- ]?over|silent video|"
            r"không lời thoại|không có giọng đọc|video không lời)\b",
            value,
            re.IGNORECASE,
        )
        return not bool(explicit_silent or no_voice)

    @classmethod
    def minimum_narration_words(cls, duration_seconds: float) -> int:
        return max(4, int(float(duration_seconds) * cls.TARGET_NARRATION_WORDS_PER_SECOND + 0.999))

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
    def _project_title(cls, request: str) -> str:
        value = re.sub(r"(?im)^\s*RESEARCH_QUERY\s*[:：].*$", "", str(request or ""))
        value = re.sub(r"(?is)https?://\S+", "", value)
        value = re.sub(r"\s+", " ", value).strip(" .:-")
        value = re.sub(
            r"^(?:please\s+)?(?:create|make|produce|generate|tạo|hãy tạo|lập kế hoạch)\s+",
            "",
            value,
            flags=re.IGNORECASE,
        )
        return (value[:64].rstrip() or "AVCO Studio")

    @classmethod
    def _visual_theme(cls, request: str) -> tuple[str, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
        value = str(request or "").lower()
        if any(term in value for term in ("bất động sản", "real estate", "property", "apartment", "căn hộ", "nhà đất")):
            key = "property"
        elif any(term in value for term in ("nhà hàng", "restaurant", "food", "món ăn", "cafe", "cà phê", "coffee")):
            key = "food"
        elif any(term in value for term in ("mỹ phẩm", "skincare", "beauty", "cosmetic", "serum", "makeup")):
            key = "beauty"
        elif any(term in value for term in ("technology", "software", "công nghệ", "app", "phần mềm", "ai platform")):
            key = "technology"
        elif any(term in value for term in ("doanh nghiệp", "business", "corporate", "company", "dịch vụ", "service")):
            key = "business"
        else:
            key = "general"
        return cls.THEMES[key]

    @classmethod
    def _draw_scene(
        cls,
        path: Path,
        project_title: str,
        scene: dict[str, Any],
        total_scenes: int,
        duration: int,
        theme: tuple[str, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]],
    ) -> None:
        theme_label, top, bottom, accent = theme
        image = Image.new("RGB", (cls.WIDTH, cls.HEIGHT))
        draw = ImageDraw.Draw(image)

        for y in range(cls.HEIGHT):
            ratio = y / max(1, cls.HEIGHT - 1)
            color = tuple(int(top[i] * (1 - ratio) + bottom[i] * ratio) for i in range(3))
            draw.line((0, y, cls.WIDTH, y), fill=color)

        # Reusable abstract visual motif; industry-specific footage requires a separate image/video provider.
        draw.ellipse((790, 85, 1195, 490), outline=accent, width=5)
        draw.ellipse((850, 145, 1135, 430), outline=accent, width=2)
        draw.rounded_rectangle((900, 205, 1085, 455), radius=30, outline=accent, width=4)
        draw.line((935, 330, 1050, 330), fill=accent, width=5)
        draw.ellipse((975, 270, 1035, 330), fill=accent)

        draw.text((76, 50), f"AVCO STUDIO  /  {theme_label}", fill=accent, font=cls._font(18, True))
        draw.text((76, 92), project_title, fill=(250, 247, 240), font=cls._font(29, True))
        draw.text(
            (76, 220),
            f"SCENE {scene['index']:02d} / {total_scenes:02d}",
            fill=accent,
            font=cls._font(22, True),
        )
        label = str(scene.get("label") or f"Scene {scene['index']}")
        lines = cls._wrap(draw, label, cls._font(34, True), 720)
        y = 275
        for line in lines[:5]:
            draw.text((76, y), line, fill=(255, 250, 242), font=cls._font(34, True))
            y += 48

        start = int(scene["start_seconds"])
        end = int(scene["end_seconds"])
        draw.text(
            (76, 575),
            f"{start:02d}s  —  {end:02d}s",
            fill=accent,
            font=cls._font(20, True),
        )
        draw.rounded_rectangle((76, 635, 1204, 649), radius=7, fill=(73, 73, 78))
        progress = max(0.0, min(1.0, float(scene["end_seconds"]) / duration))
        draw.rounded_rectangle(
            (76, 635, 76 + int(1128 * progress), 649),
            radius=7,
            fill=accent,
        )
        image.save(path, format="PNG", optimize=True)

    @staticmethod
    def _extract_narration(creative_script: str, scenes: list[dict[str, Any]]) -> str:
        text = str(creative_script or "")
        utterances = []
        marker = re.compile(
            r"(?:voice[\s_-]?over|voiceover|\bVO\b|lời thoại|thuyết minh|narration|dialogue)"
            r"(?:\s*\[[^\]]+\])?\s*[:：]\s*(.+)",
            re.IGNORECASE,
        )
        for line in text.splitlines():
            match = marker.search(line)
            if match:
                spoken = match.group(1).strip(" \t\"“”'")
                if spoken and not re.fullmatch(r"(?:none|n/?a|silence|silent|[—–-])", spoken, re.I):
                    utterances.append(spoken)
        # Visual descriptions are not spoken copy. When no explicit VO/dialogue
        # lines exist, return empty so TTS preflight can request a proper script rewrite.
        if utterances:
            return " ".join(utterances)[:6000]
        return ""

    @staticmethod
    def _extended80_to_float(value: bytes) -> float | None:
        """Decode the 80-bit IEEE extended sample-rate field used by AIFF."""
        if len(value) != 10:
            return None
        exponent_word = int.from_bytes(value[:2], "big")
        exponent = exponent_word & 0x7FFF
        mantissa = int.from_bytes(value[2:], "big")
        if exponent == 0x7FFF or mantissa == 0:
            return None
        sign = -1.0 if exponent_word & 0x8000 else 1.0
        return sign * (mantissa / float(1 << 63)) * (2.0 ** (exponent - 16383))

    @staticmethod
    def _audio_duration_seconds(path: Path) -> float | None:
        """Read AIFF/AIFF-C duration without relying on Python's deprecated aifc module."""
        try:
            with path.open("rb") as stream:
                header = stream.read(12)
                if len(header) == 12 and header[:4] == b"FORM" and header[8:12] in {b"AIFF", b"AIFC"}:
                    while True:
                        chunk_header = stream.read(8)
                        if len(chunk_header) != 8:
                            break
                        chunk_id = chunk_header[:4]
                        chunk_size = int.from_bytes(chunk_header[4:], "big")
                        if chunk_id == b"COMM":
                            common = stream.read(min(chunk_size, 18))
                            if len(common) >= 18:
                                frames = int.from_bytes(common[2:6], "big")
                                sample_rate = VideoRenderer._extended80_to_float(common[8:18])
                                if sample_rate and sample_rate > 0:
                                    return frames / sample_rate
                            remaining = chunk_size - len(common)
                            if remaining > 0:
                                stream.seek(remaining, 1)
                            if chunk_size % 2:
                                stream.seek(1, 1)
                        else:
                            stream.seek(chunk_size + (chunk_size % 2), 1)
        except (OSError, ValueError):
            pass

        # Keep a compatibility fallback for AIFF variants supported by Python builds.
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                import aifc
                with aifc.open(str(path), "rb") as stream:
                    rate = stream.getframerate()
                    frames = stream.getnframes()
                    if rate > 0:
                        return frames / float(rate)
        except Exception:
            return None
        return None

    @staticmethod
    def _build_narration_segments(
        narration_text: str,
        scenes: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Allocate ordered VO words across scenes in proportion to scene duration.

        Equal-sized chunks can overflow short scenes when a timeline has uneven
        scene lengths. Largest-remainder allocation keeps each segment's expected
        speech duration proportional to its scene's available time.
        """
        words = str(narration_text or "").split()
        if not words or not scenes:
            return []

        weights = [
            max(0.0, float(scene.get("duration_seconds") or 0.0))
            for scene in scenes
        ]
        total_weight = sum(weights)
        if total_weight <= 0:
            return []

        exact_shares = [len(words) * weight / total_weight for weight in weights]
        word_counts = [int(share) for share in exact_shares]
        remainder = len(words) - sum(word_counts)

        # Resolve fractional ties toward later scenes so closing VO is not
        # accidentally pulled forward when scene durations are identical.
        allocation_order = sorted(
            range(len(scenes)),
            key=lambda index: (exact_shares[index] - word_counts[index], index),
            reverse=True,
        )
        for index in allocation_order[:remainder]:
            word_counts[index] += 1

        segments = []
        word_cursor = 0
        for scene_index, word_count in enumerate(word_counts):
            if word_count <= 0:
                continue
            chunk = words[word_cursor:word_cursor + word_count]
            word_cursor += word_count
            if not chunk:
                continue
            scene = scenes[scene_index]
            segments.append({
                "scene_index": scene_index,
                "start_seconds": float(scene["start_seconds"]),
                "scene_duration_seconds": float(scene["duration_seconds"]),
                "text": " ".join(chunk),
            })

        # Defensive invariant: every word is preserved exactly once and in order.
        if word_cursor != len(words):
            return []
        return segments

    @classmethod
    def validate_production_timeline(
        cls,
        production_timeline: str,
        expected_duration: float | None,
    ) -> dict[str, Any]:
        """Require one machine-readable scene row with explicit visual and VO fields."""
        text = str(production_timeline or "")
        range_pattern = re.compile(
            r"(?P<start>\d{1,3}:\d{2}|\d+(?:\.\d+)?)"
            r"\s*(?:seconds?|secs?|sec|s|giây)?\s*[-–—]\s*"
            r"(?P<end>\d{1,3}:\d{2}|\d+(?:\.\d+)?)"
            r"\s*(?:seconds?|secs?|sec|s|giây)?",
            re.IGNORECASE,
        )
        rows = []
        errors = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if "TOTAL_DURATION_SECONDS" in line.upper():
                continue
            match = range_pattern.search(line)
            if not match:
                continue

            has_scene_id = bool(re.search(
                r"\b(?:scene|shot)\s*\d+|cảnh\s*\d+",
                line,
                re.IGNORECASE,
            ))
            has_time_range_field = bool(re.search(
                r"\bTIME_RANGE\s*[:=]",
                line,
                re.IGNORECASE,
            ))
            has_visual = bool(re.search(
                r"\b(?:visual(?:/action)?|hình ảnh)\s*[:=]",
                line,
                re.IGNORECASE,
            ))
            has_vo = bool(re.search(
                r"(?:\bVO\b|voice[\s_-]?over|lời thoại|thuyết minh|dialogue)\s*[:=]",
                line,
                re.IGNORECASE,
            ))

            # Ignore a range mentioned in explanatory prose. A line explicitly
            # marked TIME_RANGE or carrying scene fields is a malformed scene row
            # if it has no SCENE/SHOT identifier and must still fail validation.
            if not has_scene_id and not (has_time_range_field or has_visual or has_vo):
                continue
            if not has_scene_id:
                errors.append(f"Line {line_number}: time range needs a SCENE/SHOT identifier.")
            if not has_visual:
                errors.append(f"Line {line_number}: missing VISUAL field.")
            if not has_vo:
                errors.append(f"Line {line_number}: missing VO field.")
            start = cls._to_seconds(match.group("start"))
            end = cls._to_seconds(match.group("end"))
            if end <= start:
                errors.append(f"Line {line_number}: scene end must be after its start.")
                continue
            rows.append({"line": line_number, "start": start, "end": end})

        if not rows:
            errors.append("No machine-readable scene rows with explicit time ranges were found.")
        else:
            exclusive = all(
                abs(rows[i]["start"] - rows[i - 1]["end"]) <= 0.01
                for i in range(1, len(rows))
            )
            inclusive = all(
                abs(rows[i]["start"] - rows[i - 1]["end"] - 1.0) <= 0.01
                for i in range(1, len(rows))
            )
            if abs(rows[0]["start"]) > 0.01:
                errors.append("Scene timeline must start at 0 seconds.")
            if not (exclusive or inclusive):
                errors.append("Scene ranges must be ordered, contiguous and non-overlapping.")
            final_end = rows[-1]["end"] + (1.0 if inclusive and not exclusive else 0.0)
            if expected_duration is not None and abs(final_end - expected_duration) > 0.01:
                errors.append(
                    f"Scene timeline ends at {final_end:g}s instead of {expected_duration:g}s."
                )

        return {
            "status": "PASS" if not errors else "FAIL",
            "scene_count": len(rows),
            "errors": errors,
            "rows": rows,
        }

    @classmethod
    def normalize_production_timeline(
        cls,
        production_timeline: str,
        expected_duration: float | None,
    ) -> dict[str, Any] | None:
        """Normalize readable scene rows to a contiguous timeline of the requested length.

        This guarded last-resort repair changes timing only. It never invents scene copy:
        each row must already contain a scene identifier, VISUAL and VO. Scene order and
        relative positive durations are preserved.
        """
        if expected_duration is None:
            return None
        target = float(expected_duration)
        if target <= 0:
            return None

        scene_pattern = re.compile(
            r"\b(?:scene|shot)\s*\d+|cảnh\s*\d+",
            re.IGNORECASE,
        )
        range_pattern = re.compile(
            r"(?P<start>\d{1,3}:\d{2}|\d+(?:\.\d+)?)"
            r"\s*(?:seconds?|secs?|sec|s|giây)?\s*[-–—]\s*"
            r"(?P<end>\d{1,3}:\d{2}|\d+(?:\.\d+)?)"
            r"\s*(?:seconds?|secs?|sec|s|giây)?",
            re.IGNORECASE,
        )

        lines = str(production_timeline or "").splitlines()
        rows = []
        for line_index, line in enumerate(lines):
            if not scene_pattern.search(line):
                continue
            match = range_pattern.search(line)
            if match is None:
                return None
            has_visual = re.search(
                r"\b(?:visual(?:/action)?|hình ảnh)\s*[:=]",
                line,
                re.IGNORECASE,
            )
            has_vo = re.search(
                r"(?:\bVO\b|voice[\s_-]?over|lời thoại|thuyết minh|dialogue)\s*[:=]",
                line,
                re.IGNORECASE,
            )
            if not has_visual or not has_vo:
                return None

            start = cls._to_seconds(match.group("start"))
            end = cls._to_seconds(match.group("end"))
            if end <= start:
                return None
            rows.append({
                "line_index": line_index,
                "match": match,
                "start": start,
                "end": end,
            })

        if not rows:
            return None

        inclusive = len(rows) > 1 and all(
            abs(rows[index]["start"] - rows[index - 1]["end"] - 1.0) <= 0.01
            for index in range(1, len(rows))
        )
        weights = [
            row["end"] - row["start"] + (1.0 if inclusive else 0.0)
            for row in rows
        ]
        if any(weight <= 0 for weight in weights):
            return None
        weight_total = sum(weights)
        if weight_total <= 0:
            return None

        def format_seconds(value: float) -> str:
            rounded = round(value, 3)
            if abs(rounded - round(rounded)) <= 0.0001:
                return str(int(round(rounded)))
            return f"{rounded:.3f}".rstrip("0").rstrip(".")

        original_end = rows[-1]["end"] + (1.0 if inclusive else 0.0)
        cursor = 0.0
        normalized_lines = list(lines)
        cumulative = 0.0
        for row_index, row in enumerate(rows):
            cumulative += weights[row_index]
            next_boundary = (
                target
                if row_index == len(rows) - 1
                else round(target * cumulative / weight_total, 3)
            )
            if next_boundary <= cursor:
                return None
            replacement = f"{format_seconds(cursor)}-{format_seconds(next_boundary)} seconds"
            match = row["match"]
            source_line = normalized_lines[row["line_index"]]
            normalized_lines[row["line_index"]] = (
                source_line[:match.start()] + replacement + source_line[match.end():]
            )
            cursor = next_boundary

        # Replace stale machine-readable total/status markers with the verified result.
        normalized_lines = [
            line for line in normalized_lines
            if not re.match(
                r"^\s*(?:TOTAL_DURATION_SECONDS|TỔNG THỜI LƯỢNG VIDEO|"
                r"SCENE_TIMELINE_(?:VALIDATION|NORMALIZATION))\s*[:=]",
                line,
                re.IGNORECASE,
            )
        ]
        normalized_lines.extend([
            f"TOTAL_DURATION_SECONDS: {format_seconds(target)}",
            f"TỔNG THỜI LƯỢNG VIDEO: {format_seconds(target)} giây",
            (
                "SCENE_TIMELINE_NORMALIZATION: deterministic timing repair; "
                f"source_end={format_seconds(original_end)}s; "
                f"target={format_seconds(target)}s"
            ),
        ])
        normalized = "\n".join(normalized_lines).strip()
        validation = cls.validate_production_timeline(normalized, target)
        if validation["status"] != "PASS":
            return None

        return {
            "timeline": normalized,
            "scene_count": len(rows),
            "source_end_seconds": round(original_end, 3),
            "target_duration_seconds": target,
            "validation": validation,
        }

    @classmethod
    def _synthesize_narration_segment(
        cls,
        say_binary: str,
        segment: dict[str, Any],
        audio_path: Path,
        rate: int,
        voice: str,
        timeout: float,
    ) -> tuple[float | None, int, int]:
        """Synthesize one scene's VO and increase its rate only when it overflows.

        The first pass preserves the configured voice speed. If the measured
        segment exceeds its scene budget, retry at a calculated higher rate,
        capped at MAX_TTS_RATE. Both preflight and final rendering use this
        helper so they apply the same timing policy.
        """
        current_rate = max(100, min(cls.MAX_TTS_RATE, int(rate)))
        scene_duration = max(0.0, float(segment["scene_duration_seconds"]))
        adjustments = 0
        measured = None

        while True:
            if audio_path.exists():
                audio_path.unlink()
            command = [say_binary, "-r", str(current_rate), "-o", str(audio_path)]
            if voice:
                command.extend(["-v", voice])
            command.append(segment["text"])
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=timeout,
            )

            measured = (
                cls._audio_duration_seconds(audio_path)
                if audio_path.exists()
                else None
            )
            if measured is None or measured <= 0:
                return measured, current_rate, adjustments

            if (
                measured <= scene_duration + cls.TTS_OVERFLOW_TOLERANCE_SECONDS
                or current_rate >= cls.MAX_TTS_RATE
                or adjustments >= cls.MAX_TTS_RATE_ADJUSTMENTS
            ):
                break

            target_duration = max(
                0.1,
                scene_duration + cls.TTS_FIT_MARGIN_SECONDS,
            )
            required_rate = math.ceil(current_rate * measured / target_duration)
            next_rate = min(
                cls.MAX_TTS_RATE,
                max(current_rate + 1, required_rate),
            )
            if next_rate <= current_rate:
                break

            current_rate = next_rate
            adjustments += 1

        return measured, current_rate, adjustments

    def measure_narration(
        self,
        request: str,
        creative_script: str,
        production_timeline: str,
    ) -> dict[str, Any]:
        """Run real local TTS before rendering and measure scene-aligned speech."""
        duration, scenes = self.build_scenes(request, creative_script, production_timeline)
        if not self._narration_required(request):
            return {
                "status": "PASS",
                "narration_required": False,
                "duration_seconds": duration,
                "narration_duration_seconds": 0.0,
                "coverage": 0.0,
                "end_seconds": 0.0,
                "segment_count": 0,
                "note": "Narration was explicitly disabled.",
            }

        say_binary = shutil.which("say")
        if not say_binary:
            return {
                "status": "FAIL",
                "narration_required": True,
                "duration_seconds": duration,
                "narration_duration_seconds": 0.0,
                "coverage": 0.0,
                "end_seconds": 0.0,
                "segment_count": 0,
                "note": "macOS say executable is unavailable; cannot preflight narration.",
            }

        narration_text = self._extract_narration(creative_script, scenes)
        segments = self._build_narration_segments(narration_text, scenes)
        try:
            rate = int(os.getenv("AVCO_TTS_RATE", "175"))
        except ValueError:
            rate = 175
        rate = max(100, min(260, rate))
        voice = os.getenv("AVCO_TTS_VOICE", "").strip()
        speech_duration = 0.0
        speech_end = 0.0
        failures = 0
        overflows = []
        rate_adjustments = 0
        max_rate_used = rate

        with tempfile.TemporaryDirectory(prefix="avco-tts-preflight-") as temp_dir:
            for index, segment in enumerate(segments, start=1):
                audio_path = Path(temp_dir) / f"segment_{index:02d}.aiff"
                try:
                    measured, applied_rate, adjustments = self._synthesize_narration_segment(
                        say_binary,
                        segment,
                        audio_path,
                        rate,
                        voice,
                        timeout=max(60, duration * 3),
                    )
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    failures += 1
                    continue

                rate_adjustments += adjustments
                max_rate_used = max(max_rate_used, applied_rate)
                if measured is None or measured <= 0:
                    failures += 1
                    continue
                scene_duration = float(segment["scene_duration_seconds"])
                speech_duration += min(measured, scene_duration)
                speech_end = max(
                    speech_end,
                    min(float(duration), float(segment["start_seconds"]) + measured),
                )
                if measured > scene_duration + 0.35:
                    overflows.append(segment["scene_index"] + 1)

        coverage = min(1.0, speech_duration / float(duration))
        reaches_end = speech_end >= duration * 0.90
        passed = (
            bool(segments)
            and failures == 0
            and not overflows
            and coverage >= self.MIN_NARRATION_COVERAGE
            and reaches_end
        )
        notes = []
        if not segments:
            notes.append("No VO lines were found in the Creative script.")
        if failures:
            notes.append(f"{failures} TTS segment(s) failed during preflight.")
        if coverage < self.MIN_NARRATION_COVERAGE:
            notes.append(
                f"Measured speech is {coverage:.1%}; required minimum is "
                f"{self.MIN_NARRATION_COVERAGE:.0%}."
            )
        if not reaches_end:
            notes.append(
                f"Last VO ends at {speech_end:.2f}s; required at least {duration * 0.90:.2f}s."
            )
        if overflows:
            notes.append(
                "VO exceeds allocated scene duration in scene(s): "
                + ", ".join(str(item) for item in overflows)
            )
        if rate_adjustments:
            notes.append(
                f"TTS rate was increased {rate_adjustments} time(s), "
                f"up to {max_rate_used} words per minute, to fit scene timing."
            )

        return {
            "status": "PASS" if passed else "FAIL",
            "narration_required": True,
            "duration_seconds": duration,
            "narration_duration_seconds": round(speech_duration, 2),
            "coverage": round(coverage, 4),
            "end_seconds": round(speech_end, 2),
            "segment_count": len(segments) - failures,
            "segment_failures": failures,
            "overflow_scenes": overflows,
            "tts_rate_adjustments": rate_adjustments,
            "max_tts_rate": max_rate_used,
            "note": " ".join(notes) if notes else "TTS preflight passed.",
        }

    def render_project(
        self,
        project_id: int | str,
        request: str,
        creative_script: str,
        production_timeline: str,
    ) -> dict[str, Any]:
        duration, scenes = self.build_scenes(request, creative_script, production_timeline)
        narration_required = self._narration_required(request)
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
            project_title = self._project_title(request)
            theme = self._visual_theme(request)
            for scene in scenes:
                image_path = temp / f"scene_{scene['index']:02d}.png"
                self._draw_scene(
                    image_path,
                    project_title,
                    scene,
                    len(scenes),
                    duration,
                    theme,
                )
                image_paths.append(image_path)

            concat_file = temp / "frames.txt"
            lines = []
            for image_path, scene in zip(image_paths, scenes):
                escaped = str(image_path).replace("'", r"'\''")
                lines.append(f"file '{escaped}'")
                lines.append(f"duration {float(scene['duration_seconds']):.3f}")
            last_escaped = str(image_paths[-1]).replace("'", r"'\''")
            lines.append(f"file '{last_escaped}'")
            concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

            narration_text = self._extract_narration(creative_script, scenes)
            narration_segments = self._build_narration_segments(narration_text, scenes)
            rendered_segments = []
            audio_mode = "silent_track"
            say_binary = shutil.which("say")
            narration_duration = 0.0
            narration_end_seconds = 0.0
            narration_overflow = False
            segment_failures = 0
            narration_rate_adjustments = 0
            narration_max_tts_rate = 0

            if narration_required and say_binary:
                try:
                    rate = int(os.getenv("AVCO_TTS_RATE", "175"))
                except ValueError:
                    rate = 175
                rate = max(100, min(self.MAX_TTS_RATE, rate))
                voice = os.getenv("AVCO_TTS_VOICE", "").strip()
                narration_max_tts_rate = rate

                for segment_index, segment in enumerate(narration_segments, start=1):
                    audio_path = temp / f"narration_{segment_index:02d}.aiff"
                    try:
                        (
                            measured_segment_duration,
                            applied_rate,
                            rate_adjustment_count,
                        ) = self._synthesize_narration_segment(
                            say_binary,
                            segment,
                            audio_path,
                            rate,
                            voice,
                            timeout=max(60, duration * 3),
                        )
                    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                        segment_failures += 1
                        continue

                    narration_rate_adjustments += rate_adjustment_count
                    narration_max_tts_rate = max(narration_max_tts_rate, applied_rate)

                    if not audio_path.exists() or audio_path.stat().st_size <= 1000:
                        segment_failures += 1
                        continue

                    if measured_segment_duration is None or measured_segment_duration <= 0:
                        measured_segment_duration = (
                            len(segment["text"].split()) / (applied_rate / 60.0)
                        )

                    scene_duration = float(segment["scene_duration_seconds"])
                    usable_speech_duration = min(measured_segment_duration, scene_duration)
                    if measured_segment_duration > scene_duration + 0.35:
                        narration_overflow = True

                    narration_duration += usable_speech_duration
                    narration_end_seconds = max(
                        narration_end_seconds,
                        min(
                            float(duration),
                            float(segment["start_seconds"]) + measured_segment_duration,
                        ),
                    )
                    rendered_segments.append({
                        "path": audio_path,
                        "start_seconds": float(segment["start_seconds"]),
                    })

                if rendered_segments:
                    audio_mode = "macos_say_timeline"

            narration_coverage = min(1.0, narration_duration / float(duration))
            if narration_required:
                narration_reaches_end = narration_end_seconds >= duration * 0.90
                audio_validation_status = (
                    "PASS"
                    if (
                        rendered_segments
                        and segment_failures == 0
                        and narration_coverage >= self.MIN_NARRATION_COVERAGE
                        and narration_reaches_end
                        and not narration_overflow
                    )
                    else "FAIL"
                )
                issues = []
                if not rendered_segments:
                    issues.append("macOS TTS did not produce narration audio.")
                if segment_failures:
                    issues.append(f"{segment_failures} narration segment(s) failed to render.")
                if narration_coverage < self.MIN_NARRATION_COVERAGE:
                    issues.append(
                        f"Measured speech covers {narration_coverage:.1%}; "
                        f"minimum is {self.MIN_NARRATION_COVERAGE:.0%}."
                    )
                if not narration_reaches_end:
                    issues.append(
                        f"Last narration ends at {narration_end_seconds:.2f}s; "
                        f"it must reach at least {duration * 0.90:.2f}s."
                    )
                if narration_overflow:
                    issues.append("At least one scene's spoken line exceeds its scene allocation.")
                audio_validation_note = (
                    "Measured scene-aligned narration passed coverage and end-position checks."
                    if not issues else " ".join(issues)
                )
            else:
                narration_coverage = 0.0
                audio_validation_status = "PASS"
                audio_validation_note = "Narration was explicitly disabled by the request."

            if narration_rate_adjustments:
                audio_validation_note = (
                    f"TTS rate adjusted {narration_rate_adjustments} time(s); "
                    f"maximum rate {narration_max_tts_rate} words per minute. "
                    + audio_validation_note
                )

            command = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_file),
            ]
            filter_parts = []
            if rendered_segments:
                for segment in rendered_segments:
                    command.extend(["-i", str(segment["path"])])
                delayed_labels = []
                for index, segment in enumerate(rendered_segments):
                    delay_ms = max(0, int(round(segment["start_seconds"] * 1000)))
                    filter_parts.append(
                        f"[{index + 1}:a]adelay=delays={delay_ms}:all=1[n{index}]"
                    )
                    delayed_labels.append(f"[n{index}]")
                if len(delayed_labels) == 1:
                    mix_filter = (
                        f"{delayed_labels[0]}apad=whole_dur={duration}[aout]"
                    )
                else:
                    mix_filter = (
                        "".join(delayed_labels)
                        + f"amix=inputs={len(delayed_labels)}:duration=longest:"
                        + "dropout_transition=0,apad="
                        + f"whole_dur={duration}[aout]"
                    )
                filter_parts.append(mix_filter)
                command.extend([
                    "-filter_complex", ";".join(filter_parts),
                    "-map", "0:v:0", "-map", "[aout]",
                ])
            else:
                command.extend([
                    "-f", "lavfi", "-i",
                    f"anullsrc=r=48000:cl=stereo:d={duration}",
                    "-map", "0:v:0", "-map", "1:a:0",
                ])

            command.extend([
                "-vf", f"fps={self.FPS},format=yuv420p",
                "-t", str(duration),
                "-ar", "48000", "-ac", "2",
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

            # Decode the final MP4 audio stream to WAV and measure its real duration.
            audio_probe_path = temp / "audio_validation.wav"
            probe_command = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(output_path),
                "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
                "-c:a", "pcm_s16le", "-f", "wav", str(audio_probe_path),
            ]
            try:
                subprocess.run(
                    probe_command,
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=max(60, duration * 5),
                )
                with wave.open(str(audio_probe_path), "rb") as audio_probe:
                    measured_audio_duration = (
                        audio_probe.getnframes() / float(audio_probe.getframerate())
                    )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, wave.Error) as exc:
                detail = getattr(exc, "stderr", "") or str(exc)
                raise RuntimeError(
                    f"Could not validate the final MP4 audio stream: {str(detail)[-1000:]}"
                ) from exc

            if abs(measured_audio_duration - duration) > 0.10:
                audio_validation_status = "FAIL"
                audio_validation_note = (
                    f"Final audio stream is {measured_audio_duration:.2f}s; "
                    f"expected {duration}s. "
                    + audio_validation_note
                )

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
            "audio_duration_seconds": round(measured_audio_duration, 2),
            "narration_required": narration_required,
            "narration_duration_seconds": round(narration_duration, 2),
            "narration_coverage": round(narration_coverage, 4),
            "narration_end_seconds": round(narration_end_seconds, 2),
            "narration_segment_count": len(rendered_segments),
            "narration_tts_rate_adjustments": narration_rate_adjustments,
            "narration_max_tts_rate": narration_max_tts_rate,
            "audio_validation_status": audio_validation_status,
            "audio_validation_note": audio_validation_note,
            "render_engine": "Pillow + FFmpeg (category-neutral local motion graphics)",
            "video_generation_type": "motion_graphics_not_diffusion_text_to_video",
            "visual_theme": theme[0],
            "project_title": project_title,
            "scenes": scenes,
        }
