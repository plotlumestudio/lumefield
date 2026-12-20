import unittest

from lumefield import moves


class MoveTests(unittest.TestCase):
    def test_every_move_is_listed(self):
        self.assertEqual(len(moves.MOVE_NAMES), 9)
        for name in ("dolly-in", "dolly-out", "pan-right", "pan-left",
                     "tilt-up", "tilt-down", "orbit", "handheld", "hold"):
            self.assertIn(name, moves.MOVE_NAMES)

    def test_describe_has_readable_fields(self):
        for item in moves.describe():
            self.assertTrue(item["name"])
            self.assertTrue(item["label"])
            self.assertTrue(item["description"].endswith("."))

    def test_unknown_move_is_refused(self):
        with self.assertRaises(KeyError) as caught:
            moves.get("zoom-into-the-void")
        self.assertIn("dolly-in", str(caught.exception))

    def test_dolly_in_zooms_forward(self):
        move = moves.get("dolly-in")
        self.assertLess(move.zoom_at(0.0), move.zoom_at(0.5))
        self.assertLess(move.zoom_at(0.5), move.zoom_at(1.0))
        self.assertAlmostEqual(move.zoom_at(0.0), 1.0)

    def test_dolly_out_pulls_back(self):
        move = moves.get("dolly-out")
        self.assertGreater(move.zoom_at(0.0), move.zoom_at(1.0))

    def test_hold_never_moves(self):
        move = moves.get("hold")
        for progress in (0.0, 0.3, 0.7, 1.0):
            self.assertEqual(move.zoom_at(progress), 1.0)

    def test_corners_stay_inside_the_frame(self):
        width, height = 3240, 5760
        for name in moves.MOVE_NAMES:
            move = moves.get(name)
            for progress in (0.0, 0.25, 0.5, 0.75, 1.0):
                zoom = move.zoom_at(progress)
                x, y = move.corner_at(progress, zoom, width, height)
                self.assertGreaterEqual(x, 0.0, name)
                self.assertGreaterEqual(y, 0.0, name)
                self.assertLessEqual(x, width - width / zoom + 1e-6, name)
                self.assertLessEqual(y, height - height / zoom + 1e-6, name)

    def test_pan_right_travels_left_to_right(self):
        move = moves.get("pan-right")
        start = move.corner_at(0.0, move.zoom_at(0.0), 3000, 3000)[0]
        end = move.corner_at(1.0, move.zoom_at(1.0), 3000, 3000)[0]
        self.assertLess(start, end)

    def test_auto_assign_never_repeats_a_move(self):
        chosen = moves.auto_assign(9)
        self.assertEqual(len(chosen), 9)
        for first, second in zip(chosen, chosen[1:]):
            self.assertNotEqual(first, second)
        for name in chosen:
            moves.get(name)

    def test_auto_assign_respects_a_given_pool(self):
        chosen = moves.auto_assign(3, ["orbit", "hold"])
        self.assertEqual(set(chosen), {"orbit", "hold"})

    def test_auto_assign_with_no_pool_still_works(self):
        self.assertEqual(len(moves.auto_assign(2, [])), 2)


if __name__ == "__main__":
    unittest.main()
