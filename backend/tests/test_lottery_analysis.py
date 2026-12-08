import unittest

from app.core.lottery_analysis import MinhNgocLotteryService


class MinhNgocLotteryAnalysisTests(unittest.TestCase):
    STATION_URL = (
        "https://www.minhngoc.net.vn/xo-so-mien-nam/an-giang.html"
    )

    def test_directory_parser_keeps_southern_station_pages_only(self):
        html = """
        <a href="/ket-qua-xo-so/mien-nam/an-giang.html">Kết quả xổ số An Giang</a>
        <a href="/xo-so-mien-nam/tp-hcm.html">Kết quả xổ số TP. HCM</a>
        <a href="/ket-qua-xo-so/mien-nam/index-2.html">Trang 2</a>
        <a href="/ket-qua-xo-so/mien-bac/ha-noi.html">Kết quả xổ số Hà Nội</a>
        <a href="/ket-qua-xo-so/mien-nam.html">Kết quả xổ số Miền Nam</a>
        <a href="http://example.com/ket-qua-xo-so/mien-nam/other.html">External</a>
        """

        stations = MinhNgocLotteryService.parse_station_directory(html)

        self.assertEqual(
            [item["name"] for item in stations],
            ["An Giang", "TP. HCM"],
        )
        self.assertTrue(all(item["history_url"].startswith("https://www.minhngoc.net.vn/") for item in stations))

    def test_history_parser_follows_dated_pages_for_the_same_station(self):
        html = """
        <a href="/ket-qua-xo-so/mien-nam/an-giang/22-10-2026.html">22/10/2026</a>
        <a href="/ket-qua-xo-so/mien-nam/an-giang/15-10-2026.html">15/10/2026</a>
        <a href="/ket-qua-xo-so/mien-nam/dong-nai/15-10-2026.html">Đồng Nai</a>
        <a href="https://example.com/ket-qua-xo-so/mien-nam/an-giang/08-10-2026.html">External</a>
        """

        links = MinhNgocLotteryService.parse_history_page_links(
            html, self.STATION_URL
        )

        self.assertEqual(
            [item["date"] for item in links],
            ["15/10/2026", "22/10/2026"],
        )
        self.assertTrue(all("/an-giang/" in item["url"] for item in links))

    def test_special_prize_parser_preserves_leading_zeroes_and_station_code(self):
        html = """
        <div>Ngày: 03/12/2026 XSAG - Loại vé: AG-12K1</div>
        <div><a>Giải ĐB</a> 624927</div>
        <div>Ngày: 26/11/2026 XSAG - Loại vé: AG-11K4</div>
        <div><a>Giải ĐB</a> 713334</div>
        <div>Ngày: 19/11/2026 XSAG - Loại vé: AG-11K3</div>
        <div><a>Giải ĐB</a> 190579</div>
        <div>Ngày: 12/11/2026 XSAG - Loại vé: AG-11K2</div>
        <div><a>Giải ĐB</a> 011392</div>
        """

        draws = MinhNgocLotteryService.parse_special_prize_draws(
            html,
            "An Giang",
            self.STATION_URL,
        )

        self.assertEqual(len(draws), 4)
        self.assertEqual(draws[0]["draw_date"], "03/12/2026")
        self.assertEqual(draws[0]["station_code"], "XSAG")
        self.assertEqual(draws[0]["special_prize"], "624927")
        self.assertEqual(draws[-1]["special_prize"], "011392")
        self.assertEqual(len(draws[-1]["special_prize"]), 6)

    def test_station_analysis_returns_ranked_candidates_and_two_digit_endings(self):
        prizes = [
            ("03/12/2026", "624927"),
            ("26/11/2026", "713334"),
            ("19/11/2026", "190579"),
            ("12/11/2026", "011392"),
            ("05/11/2026", "557370"),
            ("29/10/2026", "111082"),
            ("22/10/2026", "456865"),
            ("15/10/2026", "120192"),
            ("08/10/2026", "987601"),
            ("01/10/2026", "624901"),
        ]
        draws = [
            {
                "station_name": "An Giang",
                "station_code": "XSAG",
                "draw_date": date,
                "special_prize": number,
            }
            for date, number in prizes
        ]

        result = MinhNgocLotteryService.analyze_station_draws(
            {"name": "An Giang"},
            draws,
        )

        self.assertEqual(result["status"], "ANALYZED")
        self.assertEqual(result["station_code"], "XSAG")
        self.assertEqual(result["sample_size"], 10)
        self.assertEqual(result["latest_special_prize"], "624927")
        self.assertEqual(len(result["top_six_digit_candidates"]), 5)
        self.assertTrue(all(len(row["number"]) == 6 for row in result["top_six_digit_candidates"]))
        self.assertTrue(all(row["heuristic_score"] > 0 for row in result["top_six_digit_candidates"]))
        self.assertLessEqual(len(result["top_last_two_digit_endings"]), 5)

    def test_walk_forward_backtest_never_trains_on_the_target_draw(self):
        prizes = [
            ("03/12/2026", "624927"),
            ("26/11/2026", "713334"),
            ("19/11/2026", "190579"),
            ("12/11/2026", "011392"),
            ("05/11/2026", "557370"),
            ("29/10/2026", "111082"),
            ("22/10/2026", "456865"),
            ("15/10/2026", "120192"),
            ("08/10/2026", "987601"),
            ("01/10/2026", "624901"),
        ]
        draws = [{
            "station_name": "An Giang",
            "station_code": "XSAG",
            "draw_date": date,
            "special_prize": number,
        } for date, number in prizes]

        report = MinhNgocLotteryService.walk_forward_backtest(
            {"name": "An Giang"},
            draws,
            top_n=5,
            minimum_training_draws=5,
        )

        self.assertEqual(report["method"], "expanding_window_walk_forward")
        self.assertEqual(report["tested_draws"], 5)
        self.assertGreaterEqual(report["exact_six_digit_top_n_hits"], 0)
        self.assertLessEqual(report["exact_six_digit_top_n_hits"], 5)
        self.assertEqual(report["random_baseline_exact_six_digit_top_n"], 0.000005)
        self.assertEqual(report["random_baseline_last_two_digit_top_n"], 0.05)

    def test_dataset_discloses_random_baseline_and_model_limitations(self):
        dataset = MinhNgocLotteryService.analyze_dataset(
            [{"name": "An Giang"}],
            [{
                "station_name": "An Giang",
                "station_code": "XSAG",
                "draw_date": "03/12/2026",
                "special_prize": "624927",
            }],
        )

        self.assertEqual(dataset["station_count"], 1)
        self.assertEqual(dataset["analyzed_station_count"], 1)
        self.assertEqual(dataset["total_draw_count"], 1)
        algorithm = dataset["algorithm"]
        self.assertEqual(algorithm["version"], "mn-special-prize-frequency-v1")
        self.assertIn("1 in 1,000,000", algorithm["random_draw_baseline"])
        self.assertIn("not", algorithm["interpretation"])


if __name__ == "__main__":
    unittest.main()
