import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.config import settings
from app.core.orchestrator import Orchestrator
from app.core.video_renderer import VideoRenderer
from app.core.web_research import WebResearchService


class WebResearchServiceTests(unittest.TestCase):
    def test_search_and_open_direct_url_uses_primary_fetch_path(self):
        service = WebResearchService()
        with (
            patch.object(
                service,
                "open_page",
                return_value={
                    "status": "FETCHED",
                    "url": "https://lottery.example/results",
                    "title": "Lottery results",
                    "text": "Verified result table",
                },
            ),
            patch.object(service, "search") as search,
        ):
            result = service.search_and_open([
                "https://lottery.example/results",
            ])

        search.assert_not_called()
        self.assertEqual(result["result_count"], 1)
        self.assertEqual(result["opened_page_count"], 1)
        self.assertEqual(result["items"][0]["evidence_status"], "FETCHED_UNVERIFIED")

    def test_search_normalizes_sources_as_unverified_leads(self):
        class FakeDDGS:
            def __init__(self, timeout=0, verify=True):
                self.timeout = timeout
                self.verify = verify

            def text(self, **kwargs):
                return [{
                    "title": "Vietnam coffee market overview",
                    "href": "https://example.com/coffee-market",
                    "body": "A sample snippet, not a verified fact.",
                    "source": "Example publisher",
                }]

        fake_module = types.SimpleNamespace(DDGS=FakeDDGS)
        with patch.dict(sys.modules, {"ddgs": fake_module}):
            result = WebResearchService().search(
                "Vietnam bottled coffee market",
                max_results=4,
                kind="text",
            )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["result_count"], 1)
        self.assertEqual(result["items"][0]["source_id"], "R1")
        self.assertEqual(result["items"][0]["evidence_status"], "NEEDS_EVIDENCE")
        self.assertIn("https://example.com/coffee-market", result["items"][0]["url"])
        self.assertTrue(result["retrieved_at"])

    def test_search_rejects_invalid_query_before_calling_provider(self):
        with self.assertRaises(ValueError):
            WebResearchService().search("  ")


    def test_ddgs_uses_valid_region_explicit_engines_and_verified_ca_bundle(self):
        captured = {}

        class FakeDDGS:
            def __init__(self, timeout=0, verify=True):
                captured["timeout"] = timeout
                captured["verify"] = verify

            def text(self, **kwargs):
                captured["search"] = kwargs
                return [{
                    "title": "Vietnam coffee category overview",
                    "href": "https://example.com/vietnam-coffee",
                    "body": "A discovery snippet.",
                }]

        fake_module = types.SimpleNamespace(DDGS=FakeDDGS)
        with patch.dict(sys.modules, {"ddgs": fake_module}):
            result = WebResearchService().search(
                "Vietnam bottled coffee",
                max_results=3,
                kind="text",
            )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(captured["search"]["region"], "us-en")
        self.assertEqual(
            captured["search"]["backend"],
            "bing,brave,duckduckgo,google,mojeek",
        )
        self.assertTrue(Path(captured["verify"]).is_file())
        self.assertNotIn("wikipedia", captured["search"]["backend"])

    def test_search_uses_google_news_rss_when_ddgs_fails(self):
        import io

        class FailingDDGS:
            def __init__(self, timeout=0, verify=True):
                self.timeout = timeout
                self.verify = verify

            def text(self, **kwargs):
                raise RuntimeError("HTTP 502 Bad Gateway")

        rss = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Vietnam bottled coffee market report</title>
            <link>https://news.google.com/rss/articles/example</link>
            <description>Market analysis and category trends.</description>
            <pubDate>Sun, 06 Dec 2026 08:00:00 GMT</pubDate>
            <source>Example News</source>
          </item>
        </channel></rss>"""

        fake_module = types.SimpleNamespace(DDGS=FailingDDGS)
        tls_context = object()
        with patch.dict(sys.modules, {"ddgs": fake_module}), patch(
            "app.core.web_research.time.sleep", return_value=None
        ), patch(
            "app.core.web_research.WebResearchService._ssl_context",
            return_value=tls_context,
        ), patch(
            "app.core.web_research.urlopen",
            return_value=io.BytesIO(rss),
        ) as mocked_urlopen:
            result = WebResearchService().search(
                "bottled coffee market Vietnam",
                max_results=3,
                kind="text",
            )

        mocked_urlopen.assert_called_once()
        self.assertIs(mocked_urlopen.call_args.kwargs["context"], tls_context)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["search_provider"], "google_news_rss")
        self.assertEqual(result["result_count"], 1)
        self.assertEqual(result["items"][0]["evidence_status"], "NEEDS_EVIDENCE")
        self.assertEqual(result["items"][0]["publisher"], "Example News")
        self.assertTrue(result["provider_errors"])


    def test_search_retries_once_after_transient_provider_error(self):
        class FakeDDGS:
            instances = []

            def __init__(self, timeout=0, verify=True):
                self.timeout = timeout
                self.verify = verify
                self.calls = 0
                self.__class__.instances.append(self)

            def text(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("HTTP 502 Bad Gateway")
                return [{
                    "title": "Recovered result",
                    "href": "https://example.com/recovered",
                    "body": "Retry succeeded.",
                }]

        fake_module = types.SimpleNamespace(DDGS=FakeDDGS)
        with patch.dict(sys.modules, {"ddgs": fake_module}), patch(
            "app.core.web_research.time.sleep", return_value=None
        ):
            result = WebResearchService().search("bottled coffee market")

        self.assertEqual(FakeDDGS.instances[0].calls, 2)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["items"][0]["title"], "Recovered result")


class ForbiddenClaimScopeTests(unittest.TestCase):
    def test_audience_and_market_analysis_mentions_are_not_product_claims(self):
        request = (
            "Create a video ad. Do not claim convenience because no product evidence "
            "was supplied."
        )
        tasks = [{
            "agent": {"code": "marketing_01", "department": "marketing"},
            "result": (
                "**Psychographics:** Tech-savvy, value convenience, and enjoy unique flavors.\n"
                "Increasing popularity of bottled coffee due to convenience and lifestyle trends.\n"
                "**Brand Value Proposition:** Focus on convenience, sustainability, and flavor variety."
            ),
        }]

        violations = Orchestrator._find_forbidden_claim_violations(request, tasks)

        self.assertEqual(len(violations), 1)
        self.assertIn("Brand Value Proposition", violations[0])
        self.assertNotIn("Psychographics", violations[0])
        self.assertNotIn("Increasing popularity", violations[0])

    def test_explicit_product_copy_still_blocks_convenience_claim(self):
        request = "Create a video ad. Do not claim convenience because no evidence is available."
        tasks = [{
            "agent": {"code": "creative_04", "department": "creative"},
            "result": "KEY MESSAGE: Convenient bottled coffee for every moment.",
        }]

        violations = Orchestrator._find_forbidden_claim_violations(request, tasks)

        self.assertEqual(len(violations), 1)
        self.assertIn("Convenient bottled coffee", violations[0])


class ClaimSanitizerTests(unittest.TestCase):
    def test_residual_public_claims_are_replaced_with_neutral_copy(self):
        request = (
            "Create a video ad. Không được tự khẳng định cà phê tiện lợi, hoàn hảo "
            "hoặc chất lượng cao vì chưa có bằng chứng."
        )
        agent = {"code": "marketing_01", "department": "marketing"}
        raw = (
            "OBJECTIVE: Create an ad highlighting convenience in bottled coffee.\n"
            "Brand Positioning: Focus on convenience as a lifestyle choice.\n"
            "Key Message: Experience the perfect blend of variety and convenience.\n"
            "CTA: Discover the perfect blend today.\n"
            "Psychographics: Tech-savvy buyers value convenience."
        )

        sanitized, count = Orchestrator._sanitize_residual_forbidden_copy(
            request, agent, raw
        )

        self.assertGreaterEqual(count, 4)
        self.assertIn("Objective: Introduce the bottled coffee", sanitized)
        self.assertIn("Brand Positioning: Introduce the bottled coffee", sanitized)
        self.assertIn("Key Message: A moment with bottled coffee.", sanitized)
        self.assertIn("CTA: Discover bottled coffee.", sanitized)
        self.assertIn("Psychographics: Tech-savvy buyers value convenience.", sanitized)
        self.assertNotIn("perfect blend", sanitized.lower())
        self.assertNotIn("highlighting convenience", sanitized.lower())

    def test_production_claim_sanitization_preserves_machine_readable_scene_rows(self):
        request = (
            "Create a 10-second video ad. Do not claim convenience "
            "because no product evidence was supplied."
        )
        agent = {"code": "production_01", "department": "production"}
        raw = (
            "SCENE 01 | TIME_RANGE: 0-5 seconds | "
            "VISUAL: Convenient premium bottle display | "
            "VO: Enjoy convenience in every moment | "
            "ON_SCREEN_TEXT: Convenient coffee | AUDIO_CUE: Music\n"
            "SCENE 02 | TIME_RANGE: 5-10 seconds | "
            "VISUAL: Close-up of bottled coffee | "
            "VO: Discover bottled coffee today | "
            "ON_SCREEN_TEXT: Bottled coffee | AUDIO_CUE: Music\n"
            "TOTAL_DURATION_SECONDS: 10"
        )

        sanitized, count = Orchestrator._sanitize_residual_forbidden_copy(
            request, agent, raw
        )
        report = VideoRenderer.validate_production_timeline(sanitized, 10)

        self.assertGreaterEqual(count, 1)
        self.assertEqual(report["status"], "PASS", report)
        self.assertIn("SCENE 01", sanitized)
        self.assertIn("TIME_RANGE: 0-5 seconds", sanitized)
        self.assertIn("VISUAL:", sanitized)
        self.assertIn("VO:", sanitized)
        self.assertNotIn("convenience", sanitized.lower())
        self.assertNotIn("premium", sanitized.lower())

    def test_claim_repair_sanitizes_when_model_repeats_the_same_claim(self):
        orchestrator = Orchestrator(model_router=None)
        orchestrator.skills.execute = AsyncMock(
            return_value=(
                "Key Message: Experience the perfect blend of convenience.",
                "local",
            )
        )
        request = "Create a video ad. Do not claim convenience or perfect blend because no evidence is available."
        agent = {"code": "marketing_01", "department": "marketing"}

        result, provider, attempts = self._run_repair(
            orchestrator, request, agent
        )

        self.assertEqual(attempts, 2)
        self.assertEqual(provider, "local")
        self.assertIn("Key Message: A moment with bottled coffee.", result)
        self.assertNotIn("convenience", result.lower())
        self.assertNotIn("perfect blend", result.lower())
        self.assertEqual(
            Orchestrator._find_forbidden_claim_violations(
                request, [{"agent": agent, "result": result}]
            ),
            [],
        )

    def _run_repair(self, orchestrator, request, agent):
        import asyncio
        return asyncio.run(orchestrator._repair_forbidden_claims(
            request=request,
            agent=agent,
            skill_code="marketing_strategy",
            result="Key Message: Experience the perfect blend of convenience.",
            provider="local",
            system_prompt="You are a marketing specialist.",
            max_attempts=2,
        ))


class ClaimRepairTests(unittest.IsolatedAsyncioTestCase):
    async def test_forbidden_claim_is_rewritten_before_quality_gate(self):
        orchestrator = Orchestrator(model_router=None)
        orchestrator.skills.execute = AsyncMock(
            return_value=("Campaign concept: a simple coffee moment.", "local")
        )
        request = (
            "Create a video ad. Do not claim premium or convenience "
            "because no product evidence was supplied."
        )
        agent = {"code": "marketing_01", "department": "marketing"}

        result, provider, attempts = await orchestrator._repair_forbidden_claims(
            request=request,
            agent=agent,
            skill_code="marketing_strategy",
            result="Key message: premium coffee with convenient quality.",
            provider="local",
            system_prompt="You are a marketing specialist.",
        )

        self.assertEqual(attempts, 1)
        self.assertEqual(provider, "local")
        self.assertEqual(result, "Campaign concept: a simple coffee moment.")
        orchestrator.skills.execute.assert_awaited_once()


class ResearchQueryTests(unittest.TestCase):
    def test_explicit_research_query_is_extracted_from_long_task_prompt(self):
        request = (
            "RESEARCH_QUERY: bottled coffee market Vietnam consumer trends\n"
            "Create a 30-second ad. Do not claim quality without evidence."
        )
        self.assertEqual(
            Orchestrator._extract_research_query(request),
            "bottled coffee market Vietnam consumer trends",
        )


    def test_search_and_open_runs_multiple_planner_generated_queries(self):
        service = WebResearchService()

        def fake_search(query, max_results=6, kind="text", timelimit=None):
            return {
                "status": "ok",
                "query": query,
                "search_provider": "fixture",
                "retrieved_at": "2026-12-08T00:00:00+00:00",
                "result_count": 2,
                "items": [
                    {"title": f"{query} source {index}", "url": f"https://example.com/{query.replace(' ', '-')}/{index}", "snippet": "lead", "source_id": f"R{index}"}
                    for index in (1, 2)
                ],
            }

        def fake_open(url, max_chars=12000):
            return {
                "status": "FETCHED",
                "url": url,
                "title": "Primary source",
                "characters": 30,
                "sha256": "a" * 64,
                "text": "Verified page content from the fixture.",
            }

        with patch.object(service, "search", side_effect=fake_search), patch.object(
            service, "open_page", side_effect=fake_open
        ):
            result = service.search_and_open([
                "official source annual revenue",
                "regulatory filing current requirements",
            ])

        self.assertEqual(len(result["queries"]), 2)
        self.assertEqual(result["result_count"], 4)
        self.assertEqual(result["opened_page_count"], 4)
        self.assertEqual(result["opened_pages"][0]["source_id"], "R1")
        self.assertEqual(result["opened_pages"][2]["source_id"], "R3")

    def test_public_research_page_policy_rejects_http_and_local_hosts(self):
        with self.assertRaises(ValueError):
            WebResearchService._assert_public_https_url("http://example.com/source")
        with self.assertRaises(ValueError):
            WebResearchService._assert_public_https_url("https://127.0.0.1/private")
        with self.assertRaises(ValueError):
            WebResearchService._assert_public_https_url("https://localhost/admin")

    def test_open_page_extracts_visible_text_and_hashes_the_content(self):
        class FakeHeaders:
            def get(self, key, default=None):
                return "text/html; charset=utf-8" if key == "Content-Type" else default

            def get_content_charset(self):
                return "utf-8"

        class FakeResponse:
            headers = FakeHeaders()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return "https://example.com/article"

            def read(self, limit):
                return (
                    b"<html><head><title>Evidence title</title><script>ignore()</script></head>"
                    b"<body><nav>Menu</nav><main><h1>Real heading</h1><p>Visible source content.</p>"
                    b"</main></body></html>"
                )

        class FakeOpener:
            def open(self, request, timeout=0):
                return FakeResponse()

        with patch.object(WebResearchService, "_assert_public_https_url"), patch(
            "app.core.web_research.build_opener", return_value=FakeOpener()
        ):
            page = WebResearchService().open_page(
                "https://example.com/article"
            )

        self.assertEqual(page["status"], "FETCHED")
        self.assertEqual(page["title"], "Evidence title")
        self.assertIn("Real heading", page["text"])
        self.assertIn("Visible source content", page["text"])
        self.assertNotIn("ignore()", page["text"])
        self.assertEqual(len(page["sha256"]), 64)


class VideoRendererTests(unittest.TestCase):

    def test_bulleted_production_rows_keep_machine_readable_fields_after_sanitizing(self):
        request = (
            "Create a 5-second bottled coffee ad. Do not claim premium "
            "because no evidence was supplied."
        )
        agent = {"code": "production_01", "department": "production"}
        source = (
            "- SCENE 01 | TIME_RANGE: 0-5 seconds | "
            "VISUAL: Bottled coffee close-up | "
            "VO: Premium bottled coffee."
        )

        sanitized, changed = Orchestrator._sanitize_residual_forbidden_copy(
            request,
            agent,
            source,
        )
        report = VideoRenderer.validate_production_timeline(sanitized, 5)

        self.assertGreater(changed, 0)
        self.assertIn("SCENE 01", sanitized)
        self.assertIn("TIME_RANGE: 0-5 seconds", sanitized)
        self.assertIn("VISUAL:", sanitized)
        self.assertIn("VO:", sanitized)
        self.assertEqual(report["status"], "PASS", report)

    def test_unscoped_time_range_in_notes_is_not_treated_as_a_scene(self):
        timeline = (
            "SCENE 01 | TIME_RANGE: 0-5 seconds | VISUAL: Opening | VO: Start.\n"
            "Duration note: 0-15 seconds is an example, not another scene.\n"
            "SCENE 02 | TIME_RANGE: 5-10 seconds | VISUAL: Closing | VO: Finish.\n"
            "TOTAL_DURATION_SECONDS: 10"
        )

        report = VideoRenderer.validate_production_timeline(timeline, 10)
        duration, scenes = VideoRenderer.build_scenes(
            "Create a 10-second video advertisement.",
            "VO: Start. Finish.",
            timeline,
        )

        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(duration, 10)
        self.assertEqual(len(scenes), 2)

    def test_scene_builder_accepts_a_contiguous_timeline(self):
        duration, scenes = VideoRenderer.build_scenes(
            "Create a 10-second video advertisement.",
            "VO: Take a quiet coffee moment.",
            (
                "Scene 1: bottle close-up (0-5 seconds)\n"
                "Scene 2: pouring coffee (5-10 seconds)\n"
                "TOTAL_DURATION_SECONDS: 10"
            ),
        )

        self.assertEqual(duration, 10)
        self.assertEqual(len(scenes), 2)
        self.assertEqual(scenes[0]["start_seconds"], 0)
        self.assertEqual(scenes[-1]["end_seconds"], 10)

    def test_render_project_creates_a_real_mp4_file(self):
        with tempfile.TemporaryDirectory(prefix="avco-render-test-") as temp_dir:
            renderer = VideoRenderer(temp_dir)
            artifact = renderer.render_project(
                987654,
                "Create a 4-second video advertisement.",
                "VO: A quiet moment with bottled coffee.",
                (
                    "Scene 1: bottle close-up (0-2 seconds)\n"
                    "Scene 2: coffee pour (2-4 seconds)\n"
                    "TOTAL_DURATION_SECONDS: 4"
                ),
            )

            output = Path(temp_dir) / artifact["file_name"]
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 10_000)
            self.assertEqual(artifact["duration_seconds"], 4)
            self.assertEqual(artifact["scene_count"], 2)
            self.assertIn(
                artifact["audio_mode"],
                {"macos_say_timeline", "silent_track"},
            )
            self.assertEqual(artifact["audio_duration_seconds"], 4)
            self.assertTrue(artifact["narration_required"])
            self.assertIn(artifact["audio_validation_status"], {"PASS", "FAIL"})

    def test_production_timeline_requires_visual_vo_and_exact_ranges(self):
        valid = (
            "SCENE 01 | TIME_RANGE: 0-5 seconds | VISUAL: Opening shot | "
            "VO: Welcome to the new space | ON_SCREEN_TEXT: Welcome | AUDIO_CUE: Music\n"
            "SCENE 02 | TIME_RANGE: 5-10 seconds | VISUAL: Interior shot | "
            "VO: Explore the living area | ON_SCREEN_TEXT: Living area | AUDIO_CUE: Music\n"
            "SCENE 03 | TIME_RANGE: 10-15 seconds | VISUAL: Closing shot | "
            "VO: Contact our team today | ON_SCREEN_TEXT: Contact | AUDIO_CUE: Music\n"
            "TOTAL_DURATION_SECONDS: 15"
        )
        report = VideoRenderer.validate_production_timeline(valid, 15)
        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["scene_count"], 3)

        invalid = (
            "SCENE 01 | TIME_RANGE: 0-5 seconds | VISUAL: Opening shot\n"
            "SCENE 02 | TIME_RANGE: 7-10 seconds | VO: Explore the interior\n"
            "TOTAL_DURATION_SECONDS: 10"
        )
        invalid_report = VideoRenderer.validate_production_timeline(invalid, 10)
        self.assertEqual(invalid_report["status"], "FAIL")
        self.assertTrue(any("VISUAL" in item for item in invalid_report["errors"]))
        self.assertTrue(any("VO" in item for item in invalid_report["errors"]))
        self.assertTrue(any("contiguous" in item for item in invalid_report["errors"]))

    def test_timeline_normalizer_repairs_short_gapped_production_output(self):
        source = (
            "SCENE 01 | TIME_RANGE: 0-5 seconds | VISUAL: Opening bottle shot | "
            "VO: A quiet start to the day.\n"
            "SCENE 02 | TIME_RANGE: 8-12 seconds | VISUAL: Coffee being poured | "
            "VO: Take a moment for yourself.\n"
            "SCENE 03 | TIME_RANGE: 14-21 seconds | VISUAL: Closing product shot | "
            "VO: Find your own coffee moment.\n"
            "TOTAL_DURATION_SECONDS: 21"
        )

        repaired = VideoRenderer.normalize_production_timeline(source, 30)

        self.assertIsNotNone(repaired)
        self.assertEqual(repaired["scene_count"], 3)
        self.assertEqual(repaired["source_end_seconds"], 21)
        self.assertEqual(repaired["target_duration_seconds"], 30)
        self.assertEqual(repaired["validation"]["status"], "PASS")
        self.assertEqual(repaired["validation"]["rows"][0]["start"], 0)
        self.assertEqual(repaired["validation"]["rows"][-1]["end"], 30)
        self.assertIn("Opening bottle shot", repaired["timeline"])
        self.assertIn("Take a moment for yourself.", repaired["timeline"])
        self.assertIn("Closing product shot", repaired["timeline"])
        self.assertIn(
            "SCENE_TIMELINE_NORMALIZATION: deterministic timing repair",
            repaired["timeline"],
        )

    def test_timeline_normalizer_does_not_invent_missing_scene_fields(self):
        incomplete = (
            "SCENE 01 | TIME_RANGE: 0-10 seconds | VISUAL: Opening shot | "
            "VO: Welcome.\n"
            "SCENE 02 | TIME_RANGE: 10-21 seconds | VISUAL: Closing shot"
        )

        self.assertIsNone(
            VideoRenderer.normalize_production_timeline(incomplete, 30)
        )

    def test_visual_theme_is_selected_from_the_business_input(self):
        property_theme = VideoRenderer._visual_theme(
            "Create a real estate advertisement for a modern apartment."
        )
        beauty_theme = VideoRenderer._visual_theme(
            "Create a skincare serum commercial."
        )
        self.assertEqual(property_theme[0], "REAL ESTATE")
        self.assertEqual(beauty_theme[0], "BEAUTY & PERSONAL CARE")
        self.assertNotIn(
            "BOTTLED COFFEE",
            VideoRenderer._project_title("Create a skincare serum commercial."),
        )

    def test_narration_extraction_collects_multiple_scene_voice_lines(self):
        script = (
            "SCENE 1 (0-5s)\n"
            "VO: Welcome to the new space.\n"
            "SCENE 2 (5-10s)\n"
            "Voice-over: Discover a place designed around your day."
        )
        narration = VideoRenderer._extract_narration(script, [])
        self.assertIn("Welcome to the new space.", narration)
        self.assertIn("Discover a place designed around your day.", narration)

    def test_narration_extraction_does_not_speak_visual_descriptions(self):
        script = (
            "SCENE 1 (0-5s)\n"
            "VISUAL: A person enters a modern apartment.\n"
            "SCENE 2 (5-10s)\n"
            "VISUAL: Camera pans across the living room."
        )
        self.assertEqual("", VideoRenderer._extract_narration(script, []))

    def test_narration_segments_follow_scene_duration_weights(self):
        scenes = [
            {"index": 1, "start_seconds": 0, "duration_seconds": 2},
            {"index": 2, "start_seconds": 2, "duration_seconds": 4},
            {"index": 3, "start_seconds": 6, "duration_seconds": 6},
            {"index": 4, "start_seconds": 12, "duration_seconds": 8},
        ]
        narration = " ".join(f"word{index}" for index in range(40))

        segments = VideoRenderer._build_narration_segments(narration, scenes)

        self.assertEqual([item["scene_index"] for item in segments], [0, 1, 2, 3])
        self.assertEqual(
            [len(item["text"].split()) for item in segments],
            [4, 8, 12, 16],
        )
        self.assertEqual(
            " ".join(item["text"] for item in segments),
            narration,
        )
        self.assertTrue(all(
            item["scene_duration_seconds"] > 0
            for item in segments
        ))

    def test_tts_preflight_avoids_overflow_for_uneven_scene_durations(self):
        timeline = (
            "SCENE 01 | TIME_RANGE: 0-2 seconds | VISUAL: Opening | VO: Start.\n"
            "SCENE 02 | TIME_RANGE: 2-6 seconds | VISUAL: Detail | VO: Continue.\n"
            "SCENE 03 | TIME_RANGE: 6-12 seconds | VISUAL: Pouring | VO: More.\n"
            "SCENE 04 | TIME_RANGE: 12-20 seconds | VISUAL: Closing | VO: Finish.\n"
            "TOTAL_DURATION_SECONDS: 20"
        )
        creative = "VO: " + " ".join(f"word{index}" for index in range(40))

        durations = iter([1.6, 3.2, 4.8, 6.4])

        def fake_say(command, **kwargs):
            output_path = Path(command[command.index("-o") + 1])
            output_path.write_bytes(b"mock-aiff-data")
            return None

        with patch("app.core.video_renderer.shutil.which", return_value="/usr/bin/say"), \
             patch("app.core.video_renderer.subprocess.run", side_effect=fake_say), \
             patch.object(
                 VideoRenderer,
                 "_audio_duration_seconds",
                 side_effect=lambda path: next(durations),
             ):
            report = VideoRenderer(tempfile.gettempdir()).measure_narration(
                "Create a 20-second video advertisement.",
                creative,
                timeline,
            )

        self.assertEqual(report["status"], "PASS", report)
        self.assertGreaterEqual(report["coverage"], 0.55)
        self.assertGreaterEqual(report["end_seconds"], 18.0)
        self.assertEqual(report["segment_count"], 4)
        self.assertEqual(report["overflow_scenes"], [])


    def test_tts_preflight_increases_rate_for_an_overflowing_scene(self):
        scenes = []
        script_lines = []
        for index in range(6):
            start = index * 5
            end = start + 5
            scenes.append(
                f"SCENE {index + 1:02d} | TIME_RANGE: {start}-{end} seconds | "
                f"VISUAL: Scene {index + 1} | VO: Spoken line for scene {index + 1}."
            )
            script_lines.append(
                f"VO: This is a longer spoken line for scene {index + 1} with useful detail."
            )
        timeline = "\n".join(scenes) + "\nTOTAL_DURATION_SECONDS: 30"
        creative = "\n".join(script_lines)
        durations = iter([5.5, 4.1, 4.0, 4.0, 4.0, 4.0, 4.0])
        observed_rates = []

        def fake_say(command, **kwargs):
            observed_rates.append(command[command.index("-r") + 1])
            output_path = Path(command[command.index("-o") + 1])
            output_path.write_bytes(b"mock-aiff-data")
            return None

        with patch("app.core.video_renderer.shutil.which", return_value="/usr/bin/say"), \
             patch("app.core.video_renderer.subprocess.run", side_effect=fake_say), \
             patch.object(
                 VideoRenderer,
                 "_audio_duration_seconds",
                 side_effect=lambda path: next(durations),
             ):
            report = VideoRenderer(tempfile.gettempdir()).measure_narration(
                "Create a 30-second video advertisement.",
                creative,
                timeline,
            )

        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["overflow_scenes"], [])
        self.assertGreater(report["tts_rate_adjustments"], 0)
        self.assertGreater(int(observed_rates[1]), int(observed_rates[0]))
        self.assertLessEqual(report["max_tts_rate"], VideoRenderer.MAX_TTS_RATE)

    def test_narration_segments_are_distributed_through_the_final_scene(self):
        scenes = [
            {"index": 1, "start_seconds": 0, "duration_seconds": 5},
            {"index": 2, "start_seconds": 5, "duration_seconds": 5},
            {"index": 3, "start_seconds": 10, "duration_seconds": 5},
            {"index": 4, "start_seconds": 15, "duration_seconds": 5},
        ]
        segments = VideoRenderer._build_narration_segments(
            "one two three four five six seven eight",
            scenes,
        )
        self.assertEqual(len(segments), 4)
        self.assertEqual(segments[0]["scene_index"], 0)
        self.assertEqual(segments[-1]["scene_index"], 3)
        self.assertEqual(segments[-1]["start_seconds"], 15)

    def test_audio_duration_parser_reads_uncompressed_aiff_header(self):
        with tempfile.TemporaryDirectory(prefix="avco-aiff-duration-") as temp_dir:
            path = Path(temp_dir) / "one_second.aiff"
            common = (
                (2).to_bytes(2, "big")
                + (44100).to_bytes(4, "big")
                + (16).to_bytes(2, "big")
                + bytes.fromhex("400eac44000000000000")
            )
            comm_chunk = b"COMM" + len(common).to_bytes(4, "big") + common
            form_payload = b"AIFF" + comm_chunk
            path.write_bytes(
                b"FORM" + len(form_payload).to_bytes(4, "big") + form_payload
            )

            measured = VideoRenderer._audio_duration_seconds(path)

        self.assertIsNotNone(measured)
        self.assertAlmostEqual(measured, 1.0, places=4)

    def test_tts_preflight_passes_when_measured_voice_reaches_the_target(self):
        scenes = []
        script_lines = []
        for index in range(6):
            start = index * 5
            end = start + 5
            scenes.append(
                f"SCENE {index + 1:02d} | TIME_RANGE: {start}-{end} seconds | "
                f"VISUAL: Scene {index + 1} | VO: This is spoken copy for scene {index + 1}."
            )
            script_lines.append(
                f"VO: This is a longer spoken line for scene {index + 1} with useful detail."
            )
        timeline = "\n".join(scenes) + "\nTOTAL_DURATION_SECONDS: 30"
        creative = "\n".join(script_lines)

        def fake_say(command, **kwargs):
            output_path = Path(command[command.index("-o") + 1])
            output_path.write_bytes(b"mock-aiff-data")
            return None

        with patch("app.core.video_renderer.shutil.which", return_value="/usr/bin/say"), \
             patch("app.core.video_renderer.subprocess.run", side_effect=fake_say), \
             patch.object(VideoRenderer, "_audio_duration_seconds", return_value=4.0):
            report = VideoRenderer(tempfile.gettempdir()).measure_narration(
                "Create a 30-second video advertisement.",
                creative,
                timeline,
            )

        self.assertEqual(report["status"], "PASS", report)
        self.assertGreaterEqual(report["coverage"], 0.55)
        self.assertGreaterEqual(report["end_seconds"], 27.0)
        self.assertEqual(report["segment_count"], 6)

    def test_tts_preflight_fails_when_narration_is_short(self):
        scenes = []
        script_lines = []
        for index in range(6):
            start = index * 5
            end = start + 5
            scenes.append(
                f"SCENE {index + 1:02d} | TIME_RANGE: {start}-{end} seconds | "
                f"VISUAL: Scene {index + 1} | VO: This is spoken copy."
            )
            script_lines.append(f"VO: Brief line for scene {index + 1}.")
        timeline = "\n".join(scenes) + "\nTOTAL_DURATION_SECONDS: 30"
        creative = "\n".join(script_lines)

        def fake_say(command, **kwargs):
            output_path = Path(command[command.index("-o") + 1])
            output_path.write_bytes(b"mock-aiff-data")
            return None

        with patch("app.core.video_renderer.shutil.which", return_value="/usr/bin/say"), \
             patch("app.core.video_renderer.subprocess.run", side_effect=fake_say), \
             patch.object(VideoRenderer, "_audio_duration_seconds", return_value=1.0):
            report = VideoRenderer(tempfile.gettempdir()).measure_narration(
                "Create a 30-second video advertisement.",
                creative,
                timeline,
            )

        self.assertEqual(report["status"], "FAIL")
        self.assertLess(report["coverage"], 0.55)
        self.assertLess(report["end_seconds"], 27.0)

    def test_narration_word_target_scales_with_video_duration(self):
        self.assertEqual(VideoRenderer.minimum_narration_words(4), 10)
        self.assertEqual(VideoRenderer.minimum_narration_words(30), 75)

    def test_explicit_silent_mode_does_not_require_narration(self):
        self.assertFalse(
            VideoRenderer._narration_required(
                "Create a 30-second video.\nAUDIO_MODE: silent"
            )
        )


class VideoQualityGateTests(unittest.TestCase):
    def setUp(self):
        self.orchestrator = Orchestrator(model_router=None)
        self.request = "Create a 30-second video advertisement for bottled coffee."

    def _tasks(self, production_result):
        return [
            {
                "agent": {"code": "research_01", "department": "research"},
                "result": "Source review: no numerical claims; NEEDS_EVIDENCE."
            },
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Concept: PROPOSED quiet coffee moment."
            },
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "A person opens a bottle and pours coffee."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": production_result,
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": json.dumps({
                    "decision": "PASS",
                    "blocking_issues": [],
                    "checks": [],
                }),
            },
        ]

    def test_video_gate_blocks_insufficient_narration(self):
        with tempfile.TemporaryDirectory(prefix="avco-video-audio-gate-") as temp_dir:
            filename = "project_9010.mp4"
            (Path(temp_dir) / filename).write_bytes(b"x" * 20_000)
            production = (
                "TOTAL_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_REQUIRED: true\n"
                "VIDEO_RENDER_STATUS: COMPLETED\n"
                f"VIDEO_RENDER_FILE: {filename}\n"
                "VIDEO_RENDER_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_SIZE_BYTES: 20000\n"
                "VIDEO_RENDER_AUDIO_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_NARRATION_REQUIRED: true\n"
                "VIDEO_RENDER_NARRATION_DURATION_SECONDS: 3\n"
                "VIDEO_RENDER_NARRATION_COVERAGE: 0.1\n"
                "VIDEO_RENDER_NARRATION_END_SECONDS: 3\n"
                "VIDEO_RENDER_SCENE_TIMELINE_VALIDATION_STATUS: PASS\n"
                "VIDEO_RENDER_AUDIO_VALIDATION_STATUS: FAIL\n"
                "VIDEO_RENDER_AUDIO_VALIDATION_NOTE: Narration is too short.\n"
            )
            with patch.object(settings, "video_artifacts_dir", temp_dir):
                gate = self.orchestrator._evaluate_quality_gate(
                    self.request,
                    self._tasks(production),
                    [],
                )

        self.assertFalse(gate["approved"])
        self.assertTrue(
            any("Audio Quality Gate" in issue or "Lời thoại không đủ dài" in issue
                for issue in gate["blocking_issues"])
        )

    def test_video_gate_blocks_narration_that_ends_early_even_when_coverage_is_high(self):
        with tempfile.TemporaryDirectory(prefix="avco-video-audio-end-gate-") as temp_dir:
            filename = "project_9011.mp4"
            (Path(temp_dir) / filename).write_bytes(b"x" * 20_000)
            production = (
                "TOTAL_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_REQUIRED: true\n"
                "VIDEO_RENDER_STATUS: COMPLETED\n"
                f"VIDEO_RENDER_FILE: {filename}\n"
                "VIDEO_RENDER_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_SIZE_BYTES: 20000\n"
                "VIDEO_RENDER_AUDIO_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_NARRATION_REQUIRED: true\n"
                "VIDEO_RENDER_NARRATION_DURATION_SECONDS: 20\n"
                "VIDEO_RENDER_NARRATION_COVERAGE: 0.67\n"
                "VIDEO_RENDER_NARRATION_END_SECONDS: 18\n"
                "VIDEO_RENDER_SCENE_TIMELINE_VALIDATION_STATUS: PASS\n"
                "VIDEO_RENDER_AUDIO_VALIDATION_STATUS: PASS\n"
            )
            with patch.object(settings, "video_artifacts_dir", temp_dir):
                gate = self.orchestrator._evaluate_quality_gate(
                    self.request,
                    self._tasks(production),
                    [],
                )

        self.assertFalse(gate["approved"])
        self.assertTrue(
            any("kết thúc quá sớm" in issue for issue in gate["blocking_issues"])
        )

    def test_web_duration_objection_alone_does_not_override_valid_marker(self):

        objection = (
            "Duration verification: the absence of a web search tool means "
            "we cannot independently validate this duration."
        )
        tasks = self._tasks(
            "TOTAL_DURATION_SECONDS: 30\n"
            "VIDEO_RENDER_REQUIRED: true\n"
            "VIDEO_RENDER_STATUS: FAILED\n"
            "VIDEO_RENDER_ERROR: This fixture should still fail because render failed."
        )
        tasks[-1]["result"] = json.dumps({
            "decision": "REVIEW_REQUIRED",
            "blocking_issues": [objection],
            "checks": [],
        })

        # Use a completed real artifact because a valid time marker alone is not
        # enough for a video-ad project to pass.
        with tempfile.TemporaryDirectory(prefix="avco-review-duration-") as temp_dir:
            filename = "project_9002.mp4"
            (Path(temp_dir) / filename).write_bytes(b"x" * 20_000)
            tasks[3]["result"] = (
                "TOTAL_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_REQUIRED: true\n"
                "VIDEO_RENDER_STATUS: COMPLETED\n"
                f"VIDEO_RENDER_FILE: {filename}\n"
                "VIDEO_RENDER_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_SIZE_BYTES: 20000\n"
                "VIDEO_RENDER_AUDIO_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_NARRATION_REQUIRED: false\n"
                "VIDEO_RENDER_SCENE_TIMELINE_VALIDATION_STATUS: PASS\n"
                "VIDEO_RENDER_AUDIO_VALIDATION_STATUS: PASS\n"
            )
            with patch.object(settings, "video_artifacts_dir", temp_dir):
                gate = self.orchestrator._evaluate_quality_gate(
                    self.request,
                    tasks,
                    [],
                )

        self.assertTrue(gate["approved"], gate)
        self.assertEqual(gate["qa_decision"], "REVIEW_REQUIRED")

    def test_video_gate_requires_a_rendered_file_and_matching_duration(self):
        with tempfile.TemporaryDirectory(prefix="avco-video-gate-") as temp_dir:
            filename = "project_9001.mp4"
            (Path(temp_dir) / filename).write_bytes(b"x" * 20_000)
            production = (
                "TOTAL_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_REQUIRED: true\n"
                "VIDEO_RENDER_STATUS: COMPLETED\n"
                f"VIDEO_RENDER_FILE: {filename}\n"
                "VIDEO_RENDER_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_SIZE_BYTES: 20000\n"
                "VIDEO_RENDER_SCENE_COUNT: 5\n"
                "VIDEO_RENDER_AUDIO_MODE: silent_track\n"
                "VIDEO_RENDER_AUDIO_DURATION_SECONDS: 30\n"
                "VIDEO_RENDER_NARRATION_REQUIRED: false\n"
                "VIDEO_RENDER_SCENE_TIMELINE_VALIDATION_STATUS: PASS\n"
                "VIDEO_RENDER_AUDIO_VALIDATION_STATUS: PASS\n"
            )
            with patch.object(settings, "video_artifacts_dir", temp_dir):
                gate = self.orchestrator._evaluate_quality_gate(
                    self.request,
                    self._tasks(production),
                    [],
                )

        self.assertTrue(gate["approved"])
        self.assertEqual(gate["status"], "APPROVED")

    def test_video_gate_blocks_when_render_failed(self):
        production = (
            "TOTAL_DURATION_SECONDS: 30\n"
            "VIDEO_RENDER_REQUIRED: true\n"
            "VIDEO_RENDER_STATUS: FAILED\n"
            "VIDEO_RENDER_ERROR: FFmpeg not available\n"
        )
        gate = self.orchestrator._evaluate_quality_gate(
            self.request,
            self._tasks(production),
            [],
        )

        self.assertFalse(gate["approved"])
        self.assertTrue(
            any("MP4 render không hoàn tất" in issue
                for issue in gate["blocking_issues"])
        )


if __name__ == "__main__":
    unittest.main()
