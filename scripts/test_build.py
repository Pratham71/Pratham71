import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build


class CoreTests(unittest.TestCase):
    def test_esc_escapes_markup(self):
        self.assertEqual(build.esc('a<b & "c"'), "a&lt;b &amp; &quot;c&quot;")

    def test_validate_rejects_bad_xml(self):
        with self.assertRaises(ValueError):
            build.validate("<svg><g></svg>")

    def test_validate_rejects_oversize(self):
        big = '<svg xmlns="http://www.w3.org/2000/svg">' + "x" * build.MAX_BYTES + "</svg>"
        with self.assertRaises(ValueError):
            build.validate(big)

    def test_validate_accepts_small_svg(self):
        build.validate('<svg xmlns="http://www.w3.org/2000/svg"/>')

    def test_write_atomic_replaces_content(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.svg"
            p.write_text("old", encoding="utf-8")
            build.write_atomic(p, "new")
            self.assertEqual(p.read_text(encoding="utf-8"), "new")
            self.assertEqual(sorted(x.name for x in Path(d).iterdir()), ["a.svg"])

    def test_icons_vendored(self):
        self.assertEqual(len(list((build.ASSETS / "icons").glob("*.svg"))), 16)

    def test_every_stack_icon_exists(self):
        for _, items in build.CONTENT["stack"]:
            for slug, _ in items:
                self.assertTrue(build.icon_d(slug).startswith("M"), slug)


class DataTests(unittest.TestCase):
    def test_lang_shares_top5_sum_100(self):
        nodes = [
            {"languages": {"edges": [{"size": 600, "node": {"name": "Python"}}, {"size": 100, "node": {"name": "Shell"}}]}},
            {"languages": {"edges": [{"size": 200, "node": {"name": "Java"}}, {"size": 50, "node": {"name": "C"}},
                                     {"size": 40, "node": {"name": "TypeScript"}}, {"size": 10, "node": {"name": "Go"}}]}},
        ]
        shares = build.lang_shares(nodes)
        self.assertEqual([n for n, _ in shares], ["Python", "Java", "Shell", "C", "TypeScript"])
        self.assertAlmostEqual(sum(p for _, p in shares), 100, delta=0.3)

    def test_lang_shares_empty(self):
        self.assertEqual(build.lang_shares([{"languages": {"edges": []}}]), [])

    def test_summarize(self):
        user = {
            "contributionsCollection": {"contributionCalendar": {"totalContributions": 7, "weeks": [
                {"contributionDays": [{"date": "2026-09-24", "contributionCount": 3}, {"date": "2026-09-25", "contributionCount": 4}]}]}},
            "repositories": {"totalCount": 13, "nodes": []},
        }
        s = build.summarize(user)
        self.assertEqual(s, {"total": 7, "repos": 13, "langs": [], "updated": "2026-09-25"})


class FontTests(unittest.TestCase):
    def test_font_face_embeds_woff2(self):
        css = build.font_face("abc $~@", "pm")
        self.assertIn("font-family:pm", css)
        self.assertIn("data:font/woff2;base64,", css)
        self.assertLess(len(css), 20_000)

    def test_missing_glyph_is_named(self):
        with self.assertRaisesRegex(ValueError, "中"):
            build.font_face("ok 中", "pm")

    def test_name_path(self):
        d, width = build.name_path("PRATHAM NAGPAL", 40)
        self.assertTrue(d.startswith("M"))
        self.assertGreater(width, 200)
        self.assertLess(width, 780)

    def test_char_w_positive(self):
        self.assertGreater(build.char_w(14), 5)


STATS = {"total": 1412, "repos": 13,
         "langs": [("Rust", 42.0), ("Python", 28.0), ("TypeScript", 15.5), ("Java", 9.5), ("JavaScript", 5.0)],
         "updated": "2026-09-25"}


def all_svgs():
    return build.build_all(STATS)


class TemplateTests(unittest.TestCase):
    def test_all_templates_valid(self):
        c = build.CONTENT
        for svg in (build.render_header(c), *(build.render_card(p) for p in c["projects"].values()),
                    build.render_stack(c["stack"]), build.render_stats(STATS)):
            build.validate(svg)

    def test_card_escapes_text(self):
        svg = build.render_card({"name": "a<b", "desc": "x & y", "lang": "C", "status": "active"})
        self.assertIn("a&lt;b", svg)
        self.assertIn("a&lt;b", svg)
        self.assertIn("x &amp; y", svg)
        build.validate(svg)

    def test_card_rejects_overlong_desc(self):
        with self.assertRaisesRegex(ValueError, "toolong"):
            build.render_card({"name": "toolong", "desc": "word " * 60, "lang": "C", "status": "active"})

    def test_card_rejects_name_that_runs_into_status(self):
        with self.assertRaisesRegex(ValueError, "collides"):
            build.render_card({"name": "x" * 34, "desc": "short", "lang": "Python", "status": "shipped"})

    def test_text_legible_on_a_phone(self):
        # 840-unit images shown ~330px wide: text under 30 units would drop below ~12px
        for name, svg in all_svgs().items():
            self.assertIn('font-size="30"', svg, name)
            for size in re.findall(r'font-size[=:]"?(\d+)', svg):
                self.assertGreaterEqual(int(size), build.MIN_TEXT, name)
            self.assertIn('viewBox="0 0 840 ', svg, name)

    def test_no_external_references(self):
        # GitHub's image proxy strips anything that loads from elsewhere
        for name, svg in all_svgs().items():
            self.assertIsNone(re.search(r'(href|src)="(?!data:)|url\((?!data:|#)|https?://(?!www\.w3\.org/2000/svg)', svg), name)

    def test_unknown_status_rejected(self):
        with self.assertRaises(ValueError):
            build.status_mark("paused", 0, 0)

    def test_stats_without_languages(self):
        svg = build.render_stats(dict(STATS, langs=[], total=0))
        self.assertIn("no language data", svg)
        build.validate(svg)

    def test_header_text_visible_without_animation(self):
        svg = build.render_header(build.CONTENT)
        self.assertNotIn("opacity:0;", svg)
        self.assertIn(" backwards", svg)

    def test_stats_have_no_streaks(self):
        self.assertNotIn("streak", build.render_stats(STATS))

    def test_projects_match_portfolio_order(self):
        self.assertEqual(list(build.CONTENT["projects"]), ["kleene-star", "homelab", "vessel", "infirmary", "ytdl"])

    def test_header_has_reduced_motion(self):
        self.assertIn("prefers-reduced-motion", build.render_header(build.CONTENT))


class MainTests(unittest.TestCase):
    def test_build_all_names(self):
        self.assertEqual(sorted(build.build_all(STATS)),
                         ["card-homelab.svg", "card-infirmary.svg", "card-kleene-star.svg", "card-vessel.svg",
                          "card-ytdl.svg", "header.svg", "stack.svg", "stats.svg"])

    def test_fetch_failure_leaves_assets_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / "stats.svg"
            old.write_text("previous", encoding="utf-8")
            orig_fetch, orig_out, orig_token = build.fetch, build.OUT, build.token

            def boom(*a):
                raise RuntimeError("api down")
            build.fetch, build.OUT, build.token = boom, Path(d), lambda: "t"
            try:
                with self.assertRaises(RuntimeError):
                    build.main()
            finally:
                build.fetch, build.OUT, build.token = orig_fetch, orig_out, orig_token
            self.assertEqual(old.read_text(encoding="utf-8"), "previous")


if __name__ == "__main__":
    unittest.main()
