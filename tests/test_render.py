import shutil
import tempfile
import unittest
from pathlib import Path

from lumefield import render
from tests.helpers import make_test_image


class SizeTests(unittest.TestCase):
    def test_native_sizes(self):
        self.assertEqual(render.output_size("9:16"), (1080, 1920))
        self.assertEqual(render.output_size("16:9"), (1920, 1080))
        self.assertEqual(render.output_size("4:5"), (1080, 1350))
        self.assertEqual(render.output_size("1:1"), (1080, 1080))

    def test_height_means_the_short_side(self):
        self.assertEqual(render.output_size("9:16", 1080), (1080, 1920))
        self.assertEqual(render.output_size("9:16", 720), (720, 1280))
        self.assertEqual(render.output_size("16:9", 720), (1280, 720))
        self.assertEqual(render.output_size("1:1", 480), (480, 480))

    def test_unknown_aspect_is_refused(self):
        with self.assertRaises(render.RenderError):
            render.output_size("21:9")


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.size = (270, 480)
        self.shot = render.Shot(Path("/tmp/whatever.jpg"), "dolly-in", 1.0)

    def test_frames_follow_the_shot_length(self):
        self.assertEqual(self.shot.frames(30), 30)
        self.assertEqual(self.shot.frames(24), 24)

    def test_expressions_are_built(self):
        expression = render.zoompan_expressions(self.shot, self.size, 30)
        self.assertEqual(expression["frames"], 30)
        for key in ("z", "x", "y"):
            self.assertTrue(expression[key].startswith("("), key)
            self.assertIn("min(max(", expression[key], key)

    def test_shot_command_encodes_h264(self):
        args = render.shot_command(self.shot, self.size, 30, Path("/tmp/out.mp4"))
        self.assertIn("libx264", args)
        self.assertIn("yuv420p", args)
        self.assertEqual(args[args.index("-frames:v") + 1], "30")
        graph = args[args.index("-vf") + 1]
        self.assertIn("zoompan", graph)
        self.assertIn("810:1440", graph)  # 3x supersampled source

    def test_single_shot_sequence_is_a_copy(self):
        args = render.sequence_command([Path("a.mp4")], [2.0], 0.5, Path("out.mp4"))
        self.assertIn("-c", args)
        self.assertIn("copy", args)

    def test_multi_shot_sequence_crossfades(self):
        args = render.sequence_command([Path("a.mp4"), Path("b.mp4"), Path("c.mp4")],
                                       [2.0, 2.0, 2.0], 0.5, Path("out.mp4"))
        graph = args[args.index("-filter_complex") + 1]
        self.assertEqual(graph.count("xfade"), 2)
        self.assertIn("offset=1.5", graph)


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="lumefield-test-"))
        cls.image = make_test_image(cls.tmp / "one.jpg")
        cls.other = make_test_image(cls.tmp / "two.jpg", 240, 320)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_one_shot_renders(self):
        target = self.tmp / "single.mp4"
        plan = render.RenderPlan([render.Shot(self.image, "dolly-in", 1.0)],
                                 aspect="9:16", height=240)
        facts = render.render(plan, target)
        self.assertTrue(target.exists())
        self.assertEqual((facts["width"], facts["height"]), (240, 426))
        self.assertAlmostEqual(facts["duration"], 1.0, delta=0.15)
        self.assertEqual(facts["shots"], 1)
        self.assertGreater(facts["bytes"], 1000)

    def test_two_shots_crossfade_to_the_right_length(self):
        target = self.tmp / "pair.mp4"
        plan = render.RenderPlan(
            [render.Shot(self.image, "pan-right", 1.0),
             render.Shot(self.other, "dolly-out", 1.0)],
            aspect="1:1", height=240, xfade=0.4)
        facts = render.render(plan, target)
        self.assertAlmostEqual(facts["duration"], 1.6, delta=0.2)
        self.assertEqual(facts["shots"], 2)
        self.assertEqual(facts["moves"], ["pan-right", "dolly-out"])

    def test_progress_reaches_one(self):
        seen = []
        plan = render.RenderPlan([render.Shot(self.image, "hold", 1.0)],
                                 aspect="1:1", height=240)
        render.render(plan, self.tmp / "progress.mp4",
                      progress=lambda fraction, message: seen.append(fraction))
        self.assertTrue(seen)
        self.assertEqual(seen[-1], 1.0)
        self.assertEqual(seen, sorted(seen))

    def test_poster_frame_is_written(self):
        target = self.tmp / "poster-source.mp4"
        plan = render.RenderPlan([render.Shot(self.image, "hold", 1.0)],
                                 aspect="1:1", height=240)
        render.render(plan, target)
        poster = render.poster(target, self.tmp / "poster.jpg", 0.5)
        self.assertTrue(poster.exists())
        self.assertGreater(poster.stat().st_size, 500)

    def test_probe_reports_the_file(self):
        target = self.tmp / "probe.mp4"
        plan = render.RenderPlan([render.Shot(self.image, "hold", 1.0)],
                                 aspect="1:1", height=240)
        render.render(plan, target)
        facts = render.probe(target)
        self.assertEqual(facts["width"], 240)
        self.assertGreater(facts["frames"], 0)

    def test_empty_plan_is_refused(self):
        with self.assertRaises(render.RenderError):
            render.render(render.RenderPlan([]), self.tmp / "none.mp4")

    def test_missing_image_is_refused(self):
        plan = render.RenderPlan([render.Shot(self.tmp / "nope.jpg", "hold", 1.0)])
        with self.assertRaises(render.RenderError):
            render.render(plan, self.tmp / "missing.mp4")

    def test_unknown_move_is_refused(self):
        plan = render.RenderPlan([render.Shot(self.image, "swoop", 1.0)])
        with self.assertRaises(KeyError):
            render.render(plan, self.tmp / "bad-move.mp4")

    def test_impossible_shot_length_is_refused(self):
        plan = render.RenderPlan([render.Shot(self.image, "hold", 0.2)])
        with self.assertRaises(render.RenderError):
            render.render(plan, self.tmp / "short.mp4")


if __name__ == "__main__":
    unittest.main()
