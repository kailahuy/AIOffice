from __future__ import annotations

import re
import unicodedata
from collections import Counter


class TaskUnderstanding:
    """Lightweight, advisory classification for arbitrary user requests.

    This layer does not decide the workflow. It gives the Project Manager a
    structured interpretation; the Project Manager remains responsible for
    choosing the actual Agents, Skills, dependencies and deliverables.
    """

    INTENT_RULES = {
        "software_development": (
            "website", "web site", "web app", "web application", "trang web",
            "tao website", "xay dung website", "ung dung", "mobile app",
            "ios app", "android app", "phan mem", "lap trinh", "source code",
            "ma nguon", "api", "backend", "frontend", "debug", "sua loi code",
            "build app", "develop software", "software development",
        ),
        "financial_analysis": (
            "chi tieu", "thu chi", "ngan sach gia dinh", "chi tieu gia dinh",
            "tai chinh gia dinh", "quan ly tai chinh", "family budget",
            "household budget", "personal finance", "financial analysis",
            "expense analysis", "expenses", "cash flow", "cashflow",
            "budget planning", "ke toan", "bao cao tai chinh", "dong tien",
            "luong", "chi phi", "khoan tiet kiem",
        ),
        "data_analysis": (
            "phan tich du lieu", "data analysis", "dataset", "excel",
            "spreadsheet", "csv", "dashboard", "thong ke", "bieu do",
            "bao cao so lieu", "data visualization", "phan tich bang du lieu",
            "thong ke tan suat", "tan suat", "xac suat", "du doan",
            "statistical analysis", "frequency analysis", "prediction",
            "predict", "algorithm", "thuat toan",
        ),
        "lottery_analysis": (
            "xo so", "xsmn", "xo so mien nam", "xo so kien thiet",
            "ket qua xo so", "giai dac biet", "dac biet",
            "lottery", "lottery results", "lottery analysis",
            "special prize", "draw results", "minh ngoc",
        ),
        "research": (
            "nghien cuu", "research", "tim hieu", "market research",
            "nghien cuu thi truong", "phan tich doi thu", "competitor analysis",
            "so sanh", "benchmark", "tong hop thong tin", "fact check",
            "kiem chung thong tin",
        ),
        "creative_media": (
            "video", "clip", "tvc", "quang cao", "dung phim", "edit video",
            "hinh anh", "tao anh", "thiet ke", "logo", "poster", "banner",
            "storyboard", "kich ban video", "voice over", "giong doc",
            "creative concept", "motion graphics",
        ),
        "writing": (
            "viet", "soan", "draft", "email", "proposal", "memo", "report",
            "bao cao", "tai lieu", "documentation", "bai viet", "noi dung",
            "hop dong", "thu", "presentation", "slide",
        ),
        "operations_automation": (
            "tu dong hoa", "automation", "workflow", "quy trinh",
            "van hanh", "tich hop", "integration", "dong bo du lieu",
            "schedule", "lich lam viec", "quy trinh cong viec",
        ),
        "business_strategy": (
            "chien luoc", "kinh doanh", "business plan", "startup",
            "ke hoach kinh doanh", "marketing", "ban hang", "sales",
            "go to market", "mo hinh kinh doanh", "business model",
        ),
    }

    HIGH_SIGNAL_TERMS = {
        "software_development": {
            "website", "web app", "web application", "trang web",
            "tao website", "xay dung website", "mobile app", "ios app",
            "android app", "ung dung", "phan mem", "api", "source code",
            "ma nguon", "lap trinh",
        },
        "financial_analysis": {
            "chi tieu gia dinh", "ngan sach gia dinh", "tai chinh gia dinh",
            "family budget", "household budget", "personal finance",
            "expense analysis", "cash flow", "cashflow",
        },
        "data_analysis": {
            "phan tich du lieu", "data analysis", "dashboard",
            "data visualization", "thong ke tan suat", "xac suat",
            "du doan", "statistical analysis", "frequency analysis",
            "algorithm", "thuat toan",
        },
        "lottery_analysis": {
            "xo so", "xsmn", "xo so kien thiet", "xo so mien nam",
            "lottery analysis", "lottery results", "special prize",
            "giai dac biet", "minh ngoc",
        },
        "research": {
            "market research", "competitor analysis", "nghien cuu thi truong",
        },
        "creative_media": {
            "video", "clip", "tvc", "dung phim", "edit video",
            "tao anh", "storyboard", "motion graphics",
        },
        "writing": {
            "proposal", "memo", "documentation", "presentation",
        },
        "operations_automation": {
            "tu dong hoa", "automation", "workflow", "integration",
        },
        "business_strategy": {
            "business plan", "ke hoach kinh doanh", "business model",
            "go to market",
        },
    }

    INTENT_SEARCH_TERMS = {
        "software_development": (
            "software", "developer", "engineering", "code", "website",
            "api", "app", "frontend", "backend", "architecture", "testing",
        ),
        "financial_analysis": (
            "finance", "financial", "budget", "expense", "cashflow",
            "accounting", "cost", "forecast", "personal", "family", "tax",
        ),
        "data_analysis": (
            "data", "analytics", "analysis", "excel", "spreadsheet",
            "statistics", "dashboard", "visualization", "report",
            "frequency", "probability", "prediction", "algorithm",
        ),
        "lottery_analysis": (
            "lottery", "draw", "special prize", "minh ngoc",
            "historical results", "frequency", "statistics",
            "data analysis", "fact checking", "source verification",
        ),
        "research": (
            "research", "market", "competitor", "customer", "trend",
            "survey", "interview", "benchmark", "verification",
        ),
        "creative_media": (
            "video", "image", "design", "creative", "script", "storyboard",
            "audio", "voice", "editing", "production", "animation",
        ),
        "writing": (
            "writing", "content", "document", "report", "proposal",
            "email", "presentation", "copywriting", "editing",
        ),
        "operations_automation": (
            "automation", "workflow", "process", "operation", "integration",
            "schedule", "resource", "monitoring",
        ),
        "business_strategy": (
            "business", "strategy", "marketing", "sales", "startup",
            "customer", "market", "revenue", "planning",
        ),
    }

    ARTIFACT_RULES = {
        "website_or_application": (
            "website", "web app", "trang web", "ung dung", "mobile app",
            "ios app", "android app", "phan mem", "api", "source code",
            "ma nguon",
        ),
        "financial_analysis_report": (
            "chi tieu", "thu chi", "ngan sach", "tai chinh", "family budget",
            "household budget", "personal finance", "expense analysis",
            "cash flow", "cashflow",
        ),
        "data_report_or_dashboard": (
            "phan tich du lieu", "data analysis", "excel", "spreadsheet",
            "csv", "dashboard", "thong ke", "bieu do",
        ),
        "lottery_analysis_report": (
            "xo so", "xsmn", "xo so mien nam", "lottery results",
            "lottery analysis", "giai dac biet", "special prize",
        ),
        "video_or_media_asset": (
            "video", "clip", "tvc", "quang cao", "hinh anh", "tao anh",
            "poster", "logo", "banner", "storyboard", "dung phim",
        ),
        "written_document": (
            "viet", "soan", "email", "proposal", "memo", "report",
            "bao cao", "tai lieu", "documentation", "hop dong", "bai viet",
            "presentation", "slide",
        ),
        "automation_or_workflow": (
            "tu dong hoa", "automation", "workflow", "quy trinh",
            "tich hop", "integration", "dong bo du lieu",
        ),
    }

    @staticmethod
    def normalize(value: str) -> str:
        text = unicodedata.normalize("NFKD", str(value or "").lower())
        text = "".join(char for char in text if not unicodedata.combining(char))
        text = text.replace("đ", "d")
        return re.sub(r"\s+", " ", text).strip()

    @classmethod
    def _matches(cls, text: str, phrase: str) -> bool:
        phrase = cls.normalize(phrase)
        if " " in phrase:
            return phrase in text
        return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))

    @classmethod
    def _score_rules(cls, text: str, rules: dict[str, tuple[str, ...]]) -> dict[str, int]:
        scores = {}
        for label, phrases in rules.items():
            strong_terms = cls.HIGH_SIGNAL_TERMS.get(label, set())
            score = sum(
                4 if cls.normalize(phrase) in strong_terms
                else 2 if " " in cls.normalize(phrase)
                else 1
                for phrase in phrases
                if cls._matches(text, phrase)
            )
            if score:
                scores[label] = score
        return scores

    def analyze(self, request: str) -> dict:
        normalized = self.normalize(request)
        scores = self._score_rules(normalized, self.INTENT_RULES)
        ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        detected = [name for name, _ in ordered]
        # Lottery is a distinct end-to-end domain workflow, not merely
        # a generic research or data-analysis task.
        primary = (
            "lottery_analysis"
            if "lottery_analysis" in detected
            else detected[0] if detected else "general"
        )
        artifacts = [
            label
            for label, phrases in self.ARTIFACT_RULES.items()
            if any(self._matches(normalized, phrase) for phrase in phrases)
        ]

        if len(detected) > 1:
            scope = "multi_domain"
        elif detected:
            scope = "single_domain"
        else:
            scope = "general"

        return {
            "scope": scope,
            "primary_intent": primary,
            "detected_intents": detected,
            "intent_scores": scores,
            "requested_artifacts": artifacts,
            "classification_method": "advisory_keyword_signals",
            "planner_guidance": [
                "Treat detected intents as hints, not a fixed workflow.",
                "Select only the Agents and Skills required by the requested outcome.",
                "For multi-domain work, identify dependencies and combine relevant capabilities.",
                "Do not run video, marketing, finance, engineering or other specialist pipelines unless the request needs them.",
                "If the request is ambiguous in a way that blocks execution, identify the missing decision instead of inventing it.",
                "Do not invent deadlines, project completion time, total work duration or effort constraints unless the user explicitly asks for them.",
                "For lottery analysis requests, verify station coverage and historical special-prize data, then apply and disclose a transparent statistical baseline; do not claim that random draws can be reliably predicted.",
            ],
        }
