import unittest

from dubbing_studio.scripts import parse_exact, parse_simple, parse_srt


class ScriptParsingTests(unittest.TestCase):
    def test_srt_accepts_bom_vtt_timestamps_and_role_prefix(self):
        lines = parse_srt(
            "\ufeffWEBVTT\n\n"
            "00:00:01.250 --> 00:00:03.500\nNick: <i>Hello &amp; goodbye</i>\n"
        )
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0].start, lines[0].end), (1.25, 3.5))
        self.assertEqual((lines[0].speaker, lines[0].text), ("Nick", "Hello & goodbye"))

    def test_simple_parser_rejects_empty_script_and_distributes_time(self):
        lines = parse_simple("Alex: Hello\nGoodbye", 10)
        self.assertEqual([(line.start, line.end) for line in lines], [(0.0, 5.0), (5.0, 10.0)])
        with self.assertRaisesRegex(ValueError, "不能为空"):
            parse_simple(" \n ", 10)

    def test_exact_parser_requires_increasing_times_and_preserves_pipe_in_text(self):
        lines = parse_exact("0 | A | One\n2 | B | This | stays")
        self.assertEqual(lines[0].end, 2)
        self.assertEqual(lines[1].text, "This | stays")
        with self.assertRaisesRegex(ValueError, "严格递增"):
            parse_exact("2 | A | One\n1 | B | Two")
        with self.assertRaisesRegex(ValueError, "有效数字"):
            parse_exact("nan | A | Invalid time")


if __name__ == "__main__":
    unittest.main()
