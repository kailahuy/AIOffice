from __future__ import annotations

import csv
import json
import random
import re
from collections import Counter
from heapq import nlargest
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path


PRIZE_COLUMNS = [
    *["Giải tám"],
    *["Giải bảy"],
    *["Giải sáu"] * 3,
    *["Giải năm"],
    *["Giải tư"] * 7,
    *["Giải ba"] * 2,
    *["Giải nhì"],
    *["Giải nhất"],
    *["Giải đặc biệt"],
]
PROVINCES = ("Đồng Nai", "Cần Thơ", "Sóc Trăng")

SOUTHERN_SCHEDULE = {
    0: ("Cà Mau", "Đồng Tháp", "TP. HCM"),
    1: ("Bạc Liêu", "Bến Tre", "Vũng Tàu"),
    2: ("Cần Thơ", "Đồng Nai", "Sóc Trăng"),
    3: ("An Giang", "Bình Thuận", "Tây Ninh"),
    4: ("Bình Dương", "Trà Vinh", "Vĩnh Long"),
    5: ("Bình Phước", "Hậu Giang", "Long An", "TP. HCM"),
    6: ("Đà Lạt", "Kiên Giang", "Tiền Giang"),
}

PROVINCE_SLUGS = {
    "An Giang": "an-giang",
    "Bạc Liêu": "bac-lieu",
    "Bến Tre": "ben-tre",
    "Bình Dương": "binh-duong",
    "Bình Phước": "binh-phuoc",
    "Bình Thuận": "binh-thuan",
    "Cà Mau": "ca-mau",
    "Cần Thơ": "can-tho",
    "Đà Lạt": "da-lat",
    "Đồng Nai": "dong-nai",
    "Đồng Tháp": "dong-thap",
    "Hậu Giang": "hau-giang",
    "Kiên Giang": "kien-giang",
    "Long An": "long-an",
    "Sóc Trăng": "soc-trang",
    "Tây Ninh": "tay-ninh",
    "Tiền Giang": "tien-giang",
    "TP. HCM": "tp-hcm",
    "Trà Vinh": "tra-vinh",
    "Vĩnh Long": "vinh-long",
    "Vũng Tàu": "vung-tau",
}


def parse_minhngoc_page(text: str) -> dict:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    date_match = re.search(
        r"TRỰC TIẾP XỔ SỐ Miền Nam -\s*(\d{1,2}/\d{1,2}/\d{4})",
        normalized,
        re.IGNORECASE,
    )
    rows = []
    for province in PROVINCES:
        marker = re.search(
            rf"{re.escape(province)}\s+L:\s*[^\s]+\s+(.*?)(?=(?:Đồng Nai|Cần Thơ|Sóc Trăng)\s+L:|Normal\s+2\s+số)",
            normalized,
            re.IGNORECASE,
        )
        if not marker:
            continue
        numbers = re.findall(r"(?<!\d)\d{2,6}(?!\d)", marker.group(1))
        if len(numbers) < 18:
            continue
        rows.append({
            "date": date_match.group(1) if date_match else "",
            "province": province,
            "numbers": numbers[:18],
            "two_digits": [str(int(item))[-2:].zfill(2) for item in numbers[:18]],
        })
    return {
        "date": date_match.group(1) if date_match else "",
        "provinces": rows,
        "complete": bool(date_match and len(rows) == 3),
    }


def schedule_for_date(draw_date: datetime) -> tuple[str, ...]:
    return SOUTHERN_SCHEDULE[draw_date.weekday()]


def province_history_urls(province: str, as_of: datetime, count: int = 520) -> list[str]:
    slug = PROVINCE_SLUGS[province]
    matching_dates = []
    cursor = as_of
    while len(matching_dates) < count:
        if province in schedule_for_date(cursor):
            matching_dates.append(cursor)
        cursor -= timedelta(days=1)
    return [
        "https://www.minhngoc.net.vn/ket-qua-xo-so/mien-nam/"
        f"{slug}/{date.strftime('%d-%m-%Y')}.html"
        for date in matching_dates
    ]


def parse_weekday_archive(text: str, provinces: tuple[str, ...]) -> dict[str, list[dict]]:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    result = {province: [] for province in provinces}
    for match in re.finditer(
        r"Thứ [^0-9]+(\d{2}/\d{2}/\d{4})\s+"
        r"Giải tám Giải bảy Giải sáu Giải năm Giải tư Giải ba Giải nhì "
        r"Giải nhất Giải Đặc Biệt(.*?)(?=KẾT QUẢ XỔ SỐ Miền Nam -|$)",
        normalized,
        re.IGNORECASE,
    ):
        date = match.group(1)
        block = match.group(2)
        for province in provinces:
            province_match = re.search(
                rf"{re.escape(province)}\s+XS[A-Z]+\s*(?:-\s*)?[^\s]+\s+(.*?)(?=(?:"
                + "|".join(re.escape(item) for item in provinces)
                + r")\s+XS[A-Z]+|Normal\s+2\s+số)",
                block,
                re.IGNORECASE,
            )
            if not province_match:
                continue
            numbers = re.findall(
                r"(?<!\d)\d{2,6}(?!\d)",
                province_match.group(1),
            )
            if len(numbers) < 18:
                continue
            result[province].append({
                "date": date,
                "province": province,
                "numbers": numbers[:18],
                "two_digits": [
                    value[-2:].zfill(2) for value in numbers[:18]
                ],
                "prizes": PRIZE_COLUMNS,
            })
    return result


def parse_province_draw(text: str, province: str, expected_date: str) -> dict | None:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    match = re.search(
        rf"Ngày:\s*{re.escape(expected_date)}.*?"
        rf"(Giải ĐB.*?)(?=Chục Số Đ\.Vị|Chục Số Đ.Vị|Đổi số trúng|In vé dò|KẾT QUẢ XỔ SỐ)",
        normalized,
        re.IGNORECASE,
    )
    if not match:
        return None
    segment = match.group(1)
    labeled = re.findall(
        r"(Giải ĐB|Giải nhất|Giải nhì|Giải ba|Giải tư|Giải năm|"
        r"Giải sáu|Giải bảy|Giải 8)\s+([^G]+)",
        segment,
        re.IGNORECASE,
    )
    ordered = []
    for prize, values in labeled:
        numbers = re.findall(r"(?<!\d)\d{2,6}(?!\d)", values)
        ordered.extend((prize, number) for number in numbers)
    if len(ordered) < 18:
        return None
    ordered = ordered[-18:]
    return {
        "date": expected_date,
        "province": province,
        "numbers": [value for _prize, value in ordered],
        "two_digits": [
            value[-2:].zfill(2) for _prize, value in ordered
        ],
        "prizes": [
            prize for prize, _value in ordered
        ],
    }


def province_walk_forward(draws: list[dict]) -> dict:
    chronological = list(reversed(draws))
    hit_top1 = 0
    hit_top5 = 0
    hit_top10 = 0
    trials = 0
    history: list[str] = []
    for draw in chronological[1:]:
        ranking = [
            number for number, _count in sorted(
                Counter(history).items(),
                key=lambda item: (-item[1], int(item[0])),
            )
        ]
        actual = set([
            draw.get("two_digits", [""])[0]
        ])
        if ranking and actual:
            trials += 1
            hit_top1 += int(bool(actual.intersection(ranking[:1])))
            hit_top5 += int(bool(actual.intersection(ranking[:5])))
            hit_top10 += int(bool(actual.intersection(ranking[:10])))
        special = next(
            (
                value[-2:].zfill(2)
                for prize, value in zip(
                    draw.get("prizes") or [],
                    draw.get("numbers") or [],
                )
                if "ĐB" in str(prize)
            ),
            "",
        )
        if special:
            history.append(special)
    flattened = [
        next(
            (
                value[-2:].zfill(2)
                for prize, value in zip(
                    draw.get("prizes") or [],
                    draw.get("numbers") or [],
                )
                if "ĐB" in str(prize)
            ),
            "",
        )
        for draw in chronological
    ]
    flattened = [number for number in flattened if number]
    ranking = sorted(
        Counter(flattened).items(),
        key=lambda item: (-item[1], int(item[0])),
    )
    random_expected = {
        "top1": 0.01,
        "top5": 0.05,
        "top10": 0.10,
    }
    return {
        "draw_count": len(draws),
        "walk_forward_trials": trials,
        "top1_hit_rate": hit_top1 / trials if trials else 0,
        "top5_hit_rate": hit_top5 / trials if trials else 0,
        "top10_hit_rate": hit_top10 / trials if trials else 0,
        "random_expected_hit_rates": random_expected,
        "improvement_vs_random": {
            "top1": (hit_top1 / trials if trials else 0) - random_expected["top1"],
            "top5": (hit_top5 / trials if trials else 0) - random_expected["top5"],
            "top10": (hit_top10 / trials if trials else 0) - random_expected["top10"],
        },
        "reliable_predictive_signal": any([
            (hit_top1 / trials if trials else 0) > random_expected["top1"] + 0.01,
            (hit_top5 / trials if trials else 0) > random_expected["top5"] + 0.02,
            (hit_top10 / trials if trials else 0) > random_expected["top10"] + 0.03,
        ]),
        "metric": "SPECIAL_PRIZE_LAST_TWO_DIGITS",
        "ranking": ranking[:30],
        "forecast_candidates": [number for number, _count in ranking[:10]],
        "confidence": (
            "INSUFFICIENT_FOR_STRONG_FORECAST"
            if len(draws) < 100
            else "EXPLORATORY"
        ),
    }


def province_analysis_files(
    current_parsed: dict,
    histories: dict[str, list[dict]],
) -> list[dict[str, str]]:
    current_date = datetime.strptime(current_parsed["date"], "%d/%m/%Y")
    forecast_date = current_date + timedelta(days=1)
    target_provinces = schedule_for_date(forecast_date)
    rows = []
    report = {
        "current_date": current_parsed["date"],
        "forecast_date": forecast_date.strftime("%d/%m/%Y"),
        "target_weekday": forecast_date.strftime("%A"),
        "target_provinces": list(target_provinces),
        "provinces": {},
        "forecast_status": "EXPLORATORY_STATISTICAL_RANKING",
        "real_prediction": False,
        "warning": (
            "Historical frequency is not a guarantee. With only 10 draws, "
            "backtest results are unstable and lottery draws remain independent."
        ),
    }
    for province in target_provinces:
        draws = histories.get(province) or []
        stats = province_walk_forward(draws)
        report["provinces"][province] = {
            **stats,
            "history_dates": [draw["date"] for draw in draws],
        }
        for draw in draws:
            for index, number in enumerate(draw["numbers"]):
                rows.append({
                    "forecast_date": report["forecast_date"],
                    "province": province,
                    "draw_date": draw["date"],
                    "prize": draw["prizes"][index],
                    "number": number,
                    "two_digits": draw["two_digits"][index],
                })
        special_tail = [
            {
                "draw_date": draw["date"],
                "special_prize": number,
                "two_digits": number[-2:].zfill(2),
            }
            for draw in draws
            for prize, number in zip(
                draw.get("prizes") or [],
                draw.get("numbers") or [],
            )
            if "ĐB" in str(prize)
        ]
        report["provinces"][province]["special_prize_history"] = special_tail
    output = StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=[
            "forecast_date", "province", "draw_date",
            "prize", "number", "two_digits",
        ],
    )
    writer.writeheader()
    writer.writerows(rows)
    markdown = (
        f"# Phân tích KQXS theo đài — {report['forecast_date']}\n\n"
        f"- Ngày phân tích: {report['current_date']}\n"
        f"- Đài ngày mai: {', '.join(target_provinces)}\n"
        f"- Số kỳ tối đa cấu hình mỗi đài: 520\n"
        f"- Trạng thái: {report['forecast_status']}\n\n"
    )
    for province, stats in report["provinces"].items():
        markdown += (
            f"## {province}\n\n"
            f"- Kỳ lấy được: {stats['draw_count']}/10\n"
            f"- Giải Đặc Biệt gần nhất: "
            f"{stats['special_prize_history'][0]['special_prize'] if stats['special_prize_history'] else 'Không có'}\n"
            f"- Top-10 đuôi Giải Đặc Biệt: {', '.join(stats['forecast_candidates']) or 'Không có'}\n"
            f"- Walk-forward Top-1: {stats['top1_hit_rate']:.2%}\n"
            f"- Walk-forward Top-5: {stats['top5_hit_rate']:.2%}\n"
            f"- Walk-forward Top-10: {stats['top10_hit_rate']:.2%}\n"
            f"- Độ tin cậy: {stats['confidence']}\n\n"
        )
    markdown += (
        "## Cảnh báo bắt buộc\n\n"
        f"{report['warning']} Đây là bảng xếp hạng thống kê, không phải xác suất "
        "được bảo đảm rằng số sẽ xuất hiện; không nên dùng để đặt cược.\n"
    )
    return [
        {"path": "data/kqxs_next_day_10draws.csv", "content": output.getvalue()},
        {"path": "reports/kqxs_next_day_analysis.json", "content": json.dumps(report, ensure_ascii=False, indent=2)},
        {"path": "reports/kqxs_next_day_analysis.md", "content": markdown},
    ]


def predict_special_prize(draws: list[dict], beam_width: int = 30) -> dict:
    """Create an exploratory six-digit special-prize forecast."""
    special_values = [
        next(
            value.zfill(6)
            for prize, value in zip(
                draw.get("prizes") or [],
                draw.get("numbers") or [],
            )
            if "ĐB" in str(prize)
        )
        for draw in reversed(draws)
        if any("ĐB" in str(prize) for prize in (draw.get("prizes") or []))
    ]
    if not special_values:
        return {
            "prediction": "",
            "alternatives": [],
            "confidence": "NO_DATA",
        }

    weights = [
        0.965 ** (len(special_values) - index - 1)
        for index in range(len(special_values))
    ]
    distributions = []
    for position in range(6):
        scores = {digit: 1.0 for digit in "0123456789"}
        for value, weight in zip(special_values, weights):
            scores[value[position]] += weight
        total = sum(scores.values())
        distributions.append({
            digit: score / total
            for digit, score in scores.items()
        })

    candidates = [("", 1.0)]
    for distribution in distributions:
        expanded = [
            (prefix + digit, score * probability)
            for prefix, score in candidates
            for digit, probability in distribution.items()
        ]
        candidates = nlargest(
            min(beam_width, len(expanded)),
            expanded,
            key=lambda item: item[1],
        )

    seen = set(special_values)
    final_candidates = [
        {
            "number": number,
            "model_score": score,
            "historically_seen": number in seen,
        }
        for number, score in candidates[:10]
        if number in {"000000"} or number not in seen
    ][:5]
    if not final_candidates:
        final_candidates = [{
            "number": candidates[0][0],
            "model_score": candidates[0][1],
            "historically_seen": True,
        }]

    exact_position_hits = []
    for index in range(1, len(special_values)):
        prior = special_values[:index]
        position_hits = 0
        for position in range(6):
            counts = Counter(value[position] for value in prior)
            predicted = sorted(
                counts.items(),
                key=lambda item: (-item[1], item[0]),
            )[0][0]
            position_hits += predicted == special_values[index][position]
        exact_position_hits.append(position_hits / 6)
    return {
        "prediction": final_candidates[0]["number"],
        "alternatives": final_candidates[1:],
        "draw_count": len(special_values),
        "mean_position_hit_rate": (
            sum(exact_position_hits) / len(exact_position_hits)
            if exact_position_hits else 0
        ),
        "random_position_hit_rate": 0.1,
        "confidence": (
            "EXPLORATORY"
            if len(special_values) >= 100
            else "INSUFFICIENT_FOR_STRONG_FORECAST"
        ),
        "method": (
            "Position-weighted Laplace digit model with 0.965 recency decay "
            "and beam search."
        ),
    }


def build_analysis(parsed: dict) -> tuple[str, dict]:
    rows = parsed.get("provinces") or []
    all_numbers = [
        value
        for row in rows
        for value in row.get("two_digits") or []
    ]
    frequencies = Counter(all_numbers)
    ranked = sorted(
        frequencies.items(),
        key=lambda item: (-item[1], int(item[0])),
    )
    output = StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=["date", "province", "prize", "number", "two_digits"],
    )
    writer.writeheader()
    for row in rows:
        for index, value in enumerate(row["numbers"]):
            prize = PRIZE_COLUMNS[index]
            writer.writerow({
                "date": row["date"],
                "province": row["province"],
                "prize": prize,
                "number": value,
                "two_digits": value[-2:].zfill(2),
            })

    expected_uniform = len(all_numbers) / 100 if all_numbers else 0
    random.seed(0)
    random_baseline = [
        f"{random.randrange(100):02d}" for _ in range(10)
    ]
    top_ten = [item[0] for item in ranked[:10]]
    report = {
        "date": parsed.get("date"),
        "complete": parsed.get("complete", False),
        "province_count": len(rows),
        "draw_count": len(all_numbers),
        "top_ten": top_ten,
        "frequencies": ranked[:30],
        "expected_uniform_frequency": expected_uniform,
        "random_baseline": random_baseline,
        "method_warning": (
            "One draw only. This is descriptive frequency, not a calibrated "
            "forecast. A valid 180-draw backtest requires historical rows not "
            "present on the fetched live page."
        ),
    }
    return output.getvalue(), report


def analysis_files(parsed: dict) -> list[dict[str, str]]:
    dataset, report = build_analysis(parsed)
    report_md = (
        f"# KQXS miền Nam — {report['date'] or 'NEEDS_EVIDENCE'}\n\n"
        f"- Trạng thái parse: {'COMPLETE' if report['complete'] else 'INCOMPLETE'}\n"
        f"- Số tỉnh: {report['province_count']}\n"
        f"- Số kết quả có thể phân tích: {report['draw_count']}\n"
        f"- Frequency kỳ vọng theo uniform: {report['expected_uniform_frequency']:.4f}\n\n"
        "## Top tần suất trong kỳ hiện tại\n\n"
        + "\n".join(
            f"- {number}: {count} lần"
            for number, count in report["frequencies"][:10]
        )
        + "\n\n## Baseline mô hình\n\n"
        f"- Random seed cố định: {', '.join(report['random_baseline'])}\n"
        "- Laplace smoothing/moving average/backtest không được chạy vì chỉ có "
        "một kỳ trong nguồn trực tiếp; cần dataset tối thiểu 180 kỳ.\n\n"
        "## Kết luận và cảnh báo\n\n"
        f"{report['method_warning']} Kết quả xổ số độc lập theo kỳ; không "
        "khuyến nghị đặt cược và không tuyên bố số nào chắc chắn sẽ ra.\n"
    )
    return [
        {"path": "data/kqxs_mien_nam.csv", "content": dataset},
        {"path": "reports/kqxs_analysis.json", "content": json.dumps(report, ensure_ascii=False, indent=2)},
        {"path": "reports/kqxs_analysis.md", "content": report_md},
    ]
