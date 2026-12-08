from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
from itertools import product
import re
import ssl
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen


class _MinhNgocPageParser(HTMLParser):
    """Collect visible page text and anchor labels without external HTML packages."""

    BLOCK_TAGS = {
        "br", "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3",
        "h4", "section", "article", "table", "hr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        self.links: list[dict[str, str]] = []
        self._anchor: dict[str, str] | None = None
        self._ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in {"script", "style", "noscript"}:
            self._ignored_depth += 1
            return
        if self._ignored_depth:
            return
        if tag in self.BLOCK_TAGS:
            self.text_parts.append(" ")
        if tag == "a":
            attrs_map = dict(attrs)
            self._anchor = {"href": attrs_map.get("href", ""), "text": ""}

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style", "noscript"} and self._ignored_depth:
            self._ignored_depth -= 1
            return
        if self._ignored_depth:
            return
        if tag == "a" and self._anchor is not None:
            if self._anchor["href"] and self._anchor["text"].strip():
                self.links.append({
                    "href": self._anchor["href"],
                    "text": " ".join(self._anchor["text"].split()),
                })
            self._anchor = None
        if tag in self.BLOCK_TAGS:
            self.text_parts.append(" ")

    def handle_data(self, data):
        if self._ignored_depth or not data:
            return
        self.text_parts.append(data)
        if self._anchor is not None:
            self._anchor["text"] += data

    @property
    def text(self) -> str:
        return " ".join(" ".join(self.text_parts).split())


class MinhNgocLotteryService:
    """Fetch Southern station history from Minh Ngoc and build a transparent baseline ranking.

    This is descriptive/statistical analysis, not a reliable prediction of a random draw.
    Only HTTPS pages on www.minhngoc.net.vn are fetched.
    """

    BASE_URL = "https://www.minhngoc.net.vn"
    SOUTHERN_INDEX_URL = "https://www.minhngoc.net.vn/kqxs/mien-nam.html"
    SCHEDULE_URL = (
        "https://www.minhngoc.net.vn/thong-tin/lich-quay-so-mo-thuong.html"
    )
    MAX_DRAWS_PER_STATION = 24
    MAX_HISTORY_PAGES_PER_STATION = 5
    RECENCY_DECAY = 0.97
    LAPLACE_ALPHA = 1.0
    ALGORITHM_VERSION = "mn-special-prize-frequency-v1"

    def __init__(self, timeout: float = 12.0, max_workers: int = 3):
        self.timeout = timeout
        self.max_workers = max(1, min(int(max_workers), 4))

    @staticmethod
    def _parse_html(html: str) -> _MinhNgocPageParser:
        parser = _MinhNgocPageParser()
        parser.feed(html or "")
        parser.close()
        return parser

    @classmethod
    def parse_station_directory(cls, html: str) -> list[dict[str, str]]:
        parser = cls._parse_html(html)
        stations = {}
        for link in parser.links:
            url = urljoin(cls.BASE_URL, link["href"])
            parsed = urlparse(url)
            path = parsed.path.lower()
            southern_result_page = path.startswith("/ket-qua-xo-so/mien-nam/")
            southern_station_page = path.startswith("/xo-so-mien-nam/")
            expected_depth = 3 if southern_result_page else 2
            if (
                parsed.scheme != "https"
                or parsed.hostname not in {"www.minhngoc.net.vn", "minhngoc.net.vn"}
                or not (southern_result_page or southern_station_page)
                or not path.endswith(".html")
                or path.count("/") != expected_depth
                or path.rsplit("/", 1)[-1].lower() == "mien-nam.html"
                or "/index-" in path
            ):
                continue
            name = re.sub(
                r"^(?:kết quả|xo so|xổ số)\s*(?:xổ số)?\s*",
                "",
                link["text"],
                flags=re.IGNORECASE,
            ).strip(" -:")
            if not name or name.lower() in {"miền nam", "mien nam"}:
                continue
            station_key = path.rsplit("/", 1)[-1].removesuffix(".html")
            existing = stations.get(station_key)
            if existing is None or southern_result_page:
                # Prefer the dated-results route when the same station is linked
                # from multiple Minh Ngoc navigation menus.
                stations[station_key] = {
                    "name": name,
                    "history_url": url,
                }
        return sorted(stations.values(), key=lambda item: item["name"].casefold())

    @classmethod
    def parse_history_page_links(
        cls,
        html: str,
        station_history_url: str,
    ) -> list[dict[str, str]]:
        """Return dated history links belonging to the same station page."""
        parser = cls._parse_html(html)
        station_path = urlparse(station_history_url).path
        station_slug = station_path.rsplit("/", 1)[-1].removesuffix(".html")
        station_prefix = f"/ket-qua-xo-so/mien-nam/{station_slug}/"
        links = {}
        for link in parser.links:
            url = urljoin(station_history_url, link["href"])
            parsed = urlparse(url)
            if (
                parsed.scheme != "https"
                or parsed.hostname not in {"www.minhngoc.net.vn", "minhngoc.net.vn"}
                or not parsed.path.startswith(station_prefix)
            ):
                continue
            date_match = re.search(r"/(\d{2})-(\d{2})-(\d{4})\.html$", parsed.path)
            if not date_match:
                continue
            date_value = f"{date_match.group(1)}/{date_match.group(2)}/{date_match.group(3)}"
            links[parsed.geturl()] = {
                "url": parsed.geturl(),
                "date": date_value,
            }
        return sorted(
            links.values(),
            key=lambda item: datetime.strptime(item["date"], "%d/%m/%Y"),
        )

    @classmethod
    def parse_special_prize_draws(
        cls,
        html: str,
        station_name: str,
        source_url: str,
        max_draws: int | None = None,
    ) -> list[dict[str, str]]:
        text = cls._parse_html(html).text
        date_markers = list(re.finditer(
            r"Ngày\s*:\s*(\d{2}/\d{2}/\d{4})",
            text,
            flags=re.IGNORECASE,
        ))
        records = []
        seen = set()
        for index, marker in enumerate(date_markers):
            end = date_markers[index + 1].start() if index + 1 < len(date_markers) else len(text)
            segment = text[marker.start():end]
            prize = re.search(
                r"(?:Giải\s*(?:ĐB|Đặc\s*Biệt)|Special\s*Prize)\s*[:\-]?\s*(\d{6})",
                segment,
                flags=re.IGNORECASE,
            )
            if not prize:
                continue
            code_match = re.search(r"\b(XS[A-Z0-9]{2,5})\b", segment)
            date_value = marker.group(1)
            key = (date_value, prize.group(1))
            if key in seen:
                continue
            seen.add(key)
            records.append({
                "station_name": station_name,
                "station_code": code_match.group(1).upper() if code_match else "",
                "draw_date": date_value,
                "special_prize": prize.group(1),
                "source_url": source_url,
            })
        records.sort(
            key=lambda item: datetime.strptime(item["draw_date"], "%d/%m/%Y"),
            reverse=True,
        )
        return records[:max_draws] if max_draws else records

    @staticmethod
    def _date_key(value: str):
        try:
            return datetime.strptime(value, "%d/%m/%Y")
        except (TypeError, ValueError):
            return datetime.min

    @classmethod
    def analyze_station_draws(
        cls,
        station: dict,
        draws: list[dict],
        top_n: int = 5,
    ) -> dict:
        valid_draws = [
            {
                **draw,
                "special_prize": str(draw.get("special_prize", "")).strip().zfill(6),
            }
            for draw in draws
            if re.fullmatch(r"\d{1,6}", str(draw.get("special_prize", "")).strip())
        ]
        ordered = sorted(
            valid_draws,
            key=lambda item: cls._date_key(item.get("draw_date")),
            reverse=True,
        )
        if not ordered:
            return {
                "station_name": station.get("name", ""),
                "station_code": "",
                "sample_size": 0,
                "latest_draw_date": None,
                "top_six_digit_candidates": [],
                "top_last_two_digit_endings": [],
                "status": "NO_HISTORY",
            }

        position_counts = [Counter() for _ in range(6)]
        ending_counts = Counter()
        ending_raw_counts = Counter()
        full_number_counts = Counter()
        last_seen = {}
        total_weight = 0.0

        for age_index, draw in enumerate(ordered):
            prize = str(draw.get("special_prize", "")).strip()
            if not re.fullmatch(r"\d{1,6}", prize):
                continue
            prize = prize.zfill(6)
            weight = cls.RECENCY_DECAY ** age_index
            total_weight += weight
            for position, digit in enumerate(prize):
                position_counts[position][digit] += weight
            ending = prize[-2:]
            ending_counts[ending] += weight
            ending_raw_counts[ending] += 1
            full_number_counts[prize] += 1
            last_seen.setdefault(ending, draw.get("draw_date"))

        alpha = cls.LAPLACE_ALPHA
        position_probabilities = []
        top_digits_by_position = []
        for counts in position_counts:
            denominator = total_weight + alpha * 10
            probabilities = {
                digit: (counts.get(digit, 0.0) + alpha) / denominator
                for digit in "0123456789"
            }
            position_probabilities.append(probabilities)
            top_digits_by_position.append(
                sorted(probabilities, key=lambda digit: (-probabilities[digit], digit))[:2]
            )

        candidates = []
        for digits in product(*top_digits_by_position):
            number = "".join(digits)
            score = 1.0
            for position, digit in enumerate(digits):
                score *= position_probabilities[position][digit]
            candidates.append({
                "number": number,
                "heuristic_score": round(score, 10),
            })
        candidates.sort(
            key=lambda item: (-item["heuristic_score"], item["number"])
        )

        top_endings = []
        for ending, weighted_count in sorted(
            ending_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )[:top_n]:
            top_endings.append({
                "ending": ending,
                "observed_count": ending_raw_counts[ending],
                "recency_weighted_count": round(weighted_count, 4),
                "last_seen": last_seen.get(ending),
            })

        latest = ordered[0]
        latest_code = next(
            (item.get("station_code") for item in ordered if item.get("station_code")),
            "",
        )
        return {
            "station_name": station.get("name", latest.get("station_name", "")),
            "station_code": latest_code,
            "sample_size": len(ordered),
            "latest_draw_date": latest.get("draw_date"),
            "latest_special_prize": str(latest.get("special_prize", "")).zfill(6),
            "top_six_digit_candidates": candidates[:top_n],
            "top_last_two_digit_endings": top_endings,
            "most_frequent_historical_special_prizes": [
                {"number": number, "count": count}
                for number, count in full_number_counts.most_common(top_n)
            ],
            "historical_special_prizes": [{
                "draw_date": draw.get("draw_date"),
                "number": str(draw.get("special_prize", "")).zfill(6),
                "source_url": draw.get("source_url"),
            } for draw in ordered],
            "status": "ANALYZED",
        }

    @classmethod
    def walk_forward_backtest(
        cls,
        station: dict,
        draws: list[dict],
        top_n: int = 5,
        minimum_training_draws: int = 5,
    ) -> dict:
        """Evaluate candidate ranks only against later historical draws.

        For each target draw, the model sees older draws only. This avoids
        leaking the target result into the ranking.
        """
        ordered = sorted(
            [
                {
                    **draw,
                    "special_prize": str(draw.get("special_prize", "")).strip().zfill(6),
                }
                for draw in draws
                if re.fullmatch(r"\d{1,6}", str(draw.get("special_prize", "")).strip())
            ],
            key=lambda item: cls._date_key(item.get("draw_date")),
            reverse=True,
        )
        exact_hits = 0
        ending_hits = 0
        tested = 0
        for target_index in range(
            len(ordered) - minimum_training_draws - 1,
            -1,
            -1,
        ):
            # ordered is newest-first; all rows after the target are older.
            training = ordered[target_index + 1:]
            target = ordered[target_index]
            if len(training) < minimum_training_draws:
                continue
            ranked = cls.analyze_station_draws(
                station,
                training,
                top_n=top_n,
            )
            actual = target["special_prize"]
            actual_ending = actual[-2:]
            ranked_numbers = {
                item["number"]
                for item in ranked.get("top_six_digit_candidates", [])
            }
            ranked_endings = {
                item["ending"]
                for item in ranked.get("top_last_two_digit_endings", [])
            }
            exact_hits += int(actual in ranked_numbers)
            ending_hits += int(actual_ending in ranked_endings)
            tested += 1

        return {
            "method": "expanding_window_walk_forward",
            "minimum_training_draws": minimum_training_draws,
            "tested_draws": tested,
            "top_n": top_n,
            "exact_six_digit_top_n_hits": exact_hits,
            "exact_six_digit_top_n_hit_rate": (
                round(exact_hits / tested, 6) if tested else None
            ),
            "last_two_digit_top_n_hits": ending_hits,
            "last_two_digit_top_n_hit_rate": (
                round(ending_hits / tested, 6) if tested else None
            ),
            "random_baseline_exact_six_digit_top_n": top_n / 1_000_000,
            "random_baseline_last_two_digit_top_n": top_n / 100,
            "interpretation": (
                "Historical out-of-sample descriptive check only; the tested sample is small "
                "and does not prove future predictive advantage."
                if tested else
                "Insufficient historical draws for a walk-forward check."
            ),
        }

    @classmethod
    def analyze_dataset(
        cls,
        stations: list[dict],
        draws: list[dict],
    ) -> dict:
        grouped = defaultdict(list)
        for draw in draws:
            grouped[draw.get("station_name", "")].append(draw)

        analyses = []
        for station in stations:
            station_draws = grouped.get(station.get("name", ""), [])
            station_analysis = cls.analyze_station_draws(
                station,
                station_draws,
            )
            station_analysis["walk_forward_backtest"] = cls.walk_forward_backtest(
                station,
                station_draws,
                top_n=5,
            )
            analyses.append(station_analysis)
        return {
            "algorithm": {
                "version": cls.ALGORITHM_VERSION,
                "window": (
                    f"Up to {cls.MAX_DRAWS_PER_STATION} most recent available "
                    "special-prize draws for each station"
                ),
                "features": [
                    "Recency-weighted frequency of each digit at each of six positions",
                    "Laplace smoothing (alpha=1) to avoid zero-frequency positions",
                    "Recency-weighted frequency of the final two digits",
                    "Candidate six-digit strings generated from the two highest-ranked digits at each position",
                    "Chronological expanding-window walk-forward backtest against later unseen draws",
                ],
                "recency_decay": cls.RECENCY_DECAY,
                "laplace_alpha": cls.LAPLACE_ALPHA,
                "assumption": (
                    "The six digit positions are treated as independent for candidate ranking; "
                    "this is a transparent heuristic, not a calibrated probability model."
                ),
                "interpretation": (
                    "heuristic_score ranks candidates generated by this model only; it is not "
                    "the probability that a candidate will win. Walk-forward historical hit rates "
                    "are descriptive, based on a small sample, and do not establish an edge "
                    "over a fair random draw."
                ),
                "random_draw_baseline": (
                    "If all 1,000,000 six-digit values from 000000 to 999999 are equally likely, "
                    "one exact value has a baseline probability of 1 in 1,000,000 (0.0001%)."
                ),
            },
            "station_analyses": analyses,
            "station_count": len(stations),
            "analyzed_station_count": sum(item["sample_size"] > 0 for item in analyses),
            "total_draw_count": sum(item["sample_size"] for item in analyses),
        }

    def _fetch_html(self, url: str) -> str:
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in {"www.minhngoc.net.vn", "minhngoc.net.vn"}
        ):
            raise ValueError("Only HTTPS pages on minhngoc.net.vn are allowed.")
        request = Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml",
            },
            method="GET",
        )
        try:
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = ssl.create_default_context()

        with urlopen(request, timeout=self.timeout, context=context) as response:
            final_url = urlparse(response.geturl())
            if (
                final_url.scheme != "https"
                or final_url.hostname not in {"www.minhngoc.net.vn", "minhngoc.net.vn"}
            ):
                raise ValueError("The source redirected outside the allowed Minh Ngoc domain.")
            payload = response.read(3_000_000)
            charset = response.headers.get_content_charset() or "utf-8"
        return payload.decode(charset, errors="replace")

    def collect_and_analyze(self) -> dict:
        retrieved_at = datetime.now(timezone.utc).isoformat()
        errors = []
        try:
            index_html = self._fetch_html(self.SOUTHERN_INDEX_URL)
            stations = self.parse_station_directory(index_html)
        except Exception as exc:
            return {
                "status": "unavailable",
                "retrieved_at": retrieved_at,
                "source": self.SOUTHERN_INDEX_URL,
                "stations": [],
                "draws": [],
                "analysis": self.analyze_dataset([], []),
                "errors": [f"station directory: {type(exc).__name__}: {str(exc)[:300]}"],
                "warnings": [
                    "No station or prize data was inferred because the official source could not be read."
                ],
            }

        if not stations:
            errors.append("The official Southern station directory returned no station links.")

        try:
            schedule_html = self._fetch_html(self.SCHEDULE_URL)
            schedule_text = self._parse_html(schedule_html).text
            schedule_status = "FETCHED"
        except Exception as exc:
            schedule_text = ""
            schedule_status = "UNAVAILABLE"
            errors.append(f"draw schedule: {type(exc).__name__}: {str(exc)[:300]}")

        draws = []
        station_results = []

        def fetch_station(station):
            try:
                rows_by_key = {}
                page_url = station["history_url"]
                visited_urls = set()
                page_errors = []
                pages_fetched = 0

                while (
                    page_url
                    and page_url not in visited_urls
                    and pages_fetched < self.MAX_HISTORY_PAGES_PER_STATION
                    and len(rows_by_key) < self.MAX_DRAWS_PER_STATION
                ):
                    visited_urls.add(page_url)
                    html = self._fetch_html(page_url)
                    pages_fetched += 1
                    for row in self.parse_special_prize_draws(
                        html,
                        station["name"],
                        page_url,
                        self.MAX_DRAWS_PER_STATION,
                    ):
                        rows_by_key[(row["draw_date"], row["special_prize"])] = row

                    older_links = self.parse_history_page_links(
                        html,
                        station["history_url"],
                    )
                    current_rows = list(rows_by_key.values())
                    oldest_draw_date = min(
                        (
                            datetime.strptime(row["draw_date"], "%d/%m/%Y")
                            for row in current_rows
                        ),
                        default=None,
                    )
                    older_candidates = [
                        link for link in older_links
                        if (
                            oldest_draw_date is None
                            or datetime.strptime(link["date"], "%d/%m/%Y") < oldest_draw_date
                        )
                        and link["url"] not in visited_urls
                    ]
                    if not older_candidates:
                        break
                    # Fetch the nearest preceding draw first; do not jump to the
                    # oldest archive page while skipping recent history.
                    next_page = max(
                        older_candidates,
                        key=lambda item: datetime.strptime(item["date"], "%d/%m/%Y"),
                    )
                    page_url = next_page["url"]

                rows = sorted(
                    rows_by_key.values(),
                    key=lambda item: self._date_key(item["draw_date"]),
                    reverse=True,
                )[:self.MAX_DRAWS_PER_STATION]
                if not rows:
                    return station, [], "No six-digit special-prize records were parsed."
                return {
                    **station,
                    "pages_fetched": pages_fetched,
                    "oldest_draw_date": rows[-1]["draw_date"],
                }, rows, None
            except Exception as exc:
                return station, [], f"{type(exc).__name__}: {str(exc)[:240]}"

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            for station_result, rows, error in executor.map(fetch_station, stations):
                draws.extend(rows)
                station_results.append({
                    **station_result,
                    "draw_count": len(rows),
                    "latest_draw_date": rows[0]["draw_date"] if rows else None,
                    "oldest_draw_date": rows[-1]["draw_date"] if rows else None,
                    "latest_special_prize": rows[0]["special_prize"] if rows else None,
                    "fetch_status": "OK" if rows else "NO_DATA",
                    "error": error,
                })
                if error:
                    errors.append(f"{station['name']}: {error}")
                elif not rows:
                    errors.append(f"{station['name']}: no six-digit special-prize records parsed.")

        analysis = self.analyze_dataset(stations, draws)
        all_stations_have_draws = bool(stations) and all(
            station["draw_count"] > 0 for station in station_results
        )
        status = (
            "ok" if all_stations_have_draws and schedule_status == "FETCHED"
            else "partial" if stations
            else "unavailable"
        )
        return {
            "status": status,
            "retrieved_at": retrieved_at,
            "source": self.SOUTHERN_INDEX_URL,
            "schedule_source": self.SCHEDULE_URL,
            "schedule_status": schedule_status,
            "schedule_text": schedule_text[:12000],
            "stations": station_results,
            "draws": draws,
            "analysis": analysis,
            "errors": errors,
            "warnings": [
                "The station directory and history are read from Minh Ngoc; station coverage reflects that site's current directory.",
                "Historical frequency patterns do not make a future lottery draw reliably predictable.",
                "Minh Ngoc describes live results as reference information; the signed official draw confirmation is authoritative for prize settlement.",
                "Missing history for a station is reported as missing and is never filled with invented values.",
            ],
        }
