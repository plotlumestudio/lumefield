import unittest
from pathlib import Path

from lumefield import render, studio


class SettingsTests(unittest.TestCase):
    def test_defaults_fill_in(self):
        settings = studio.clean_settings({}, 3)
        self.assertEqual(settings["aspects"], ["9:16"])
        self.assertEqual(len(settings["moves"]), 3)
        self.assertEqual(settings["seconds"], render.DEFAULT_SHOT_SECONDS)
        self.assertEqual(settings["fps"], 30)

    def test_one_aspect_string_becomes_a_list(self):
        self.assertEqual(studio.clean_settings({"aspects": "16:9"}, 1)["aspects"], ["16:9"])

    def test_repeated_aspects_are_dropped(self):
        settings = studio.clean_settings({"aspects": ["9:16", "9:16", "1:1"]}, 1)
        self.assertEqual(settings["aspects"], ["9:16", "1:1"])

    def test_too_many_aspects_are_refused(self):
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"aspects": ["9:16", "16:9", "1:1", "4:5"]}, 1)

    def test_unknown_aspect_is_refused(self):
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"aspects": ["21:9"]}, 1)

    def test_empty_aspect_list_is_refused(self):
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"aspects": []}, 1)

    def test_moves_must_match_the_photo_count(self):
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"moves": ["dolly-in"]}, 3)

    def test_unknown_move_is_refused(self):
        with self.assertRaises(KeyError):
            studio.clean_settings({"moves": ["warp"]}, 1)

    def test_shot_length_limits(self):
        self.assertEqual(studio.clean_settings({"seconds": 6}, 1)["seconds"], 6.0)
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"seconds": 0.5}, 1)
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"seconds": 30}, 1)

    def test_crossfade_is_capped_to_fit_the_shot(self):
        self.assertEqual(studio.clean_settings({"seconds": 2, "xfade": 1.5}, 2)["xfade"], 1.0)
        self.assertEqual(studio.clean_settings({"seconds": 4, "xfade": 5}, 2)["xfade"], 2.0)
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"xfade": -1}, 2)

    def test_fps_choices(self):
        self.assertEqual(studio.clean_settings({"fps": 24}, 1)["fps"], 24)
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"fps": 13}, 1)

    def test_height_choices(self):
        self.assertEqual(studio.clean_settings({"height": 720}, 1)["height"], 720)
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"height": 999}, 1)

    def test_quality_limits(self):
        with self.assertRaises(render.RenderError):
            studio.clean_settings({"crf": 40}, 1)

    def test_slug_for_file_names(self):
        self.assertEqual(studio.slug("9:16"), "9x16")


class PlanTests(unittest.TestCase):
    def test_plan_carries_the_moves_and_shape(self):
        settings = studio.clean_settings({"aspects": ["4:5"], "moves": ["orbit", "hold"],
                                          "seconds": 3}, 2)
        plan = studio.build_plan([Path("a.jpg"), Path("b.jpg")], settings, "4:5")
        self.assertEqual([shot.move for shot in plan.shots], ["orbit", "hold"])
        self.assertEqual(plan.aspect, "4:5")
        self.assertEqual(plan.size(), (1080, 1350))
        self.assertAlmostEqual(plan.total_seconds(), 5.4, delta=0.01)


if __name__ == "__main__":
    unittest.main()
