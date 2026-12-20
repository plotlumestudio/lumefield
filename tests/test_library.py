import shutil
import tempfile
import unittest
from pathlib import Path

from lumefield.library import Library


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lumefield-lib-"))
        self.library = Library(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_new_id_is_safe(self):
        entry_id = self.library.new_id()
        self.assertGreaterEqual(len(entry_id), 8)
        self.assertTrue(self.library.entry_dir(entry_id).name.endswith(entry_id[-6:]))

    def test_create_writes_a_shot_list(self):
        entry_id = self.library.new_id()
        folder = self.library.create(entry_id, {"images": ["a.jpg"], "settings": {}})
        self.assertTrue((folder / "shotlist.json").exists())
        self.assertTrue((folder / "source").is_dir())
        self.assertEqual(self.library.shotlist(entry_id)["images"], ["a.jpg"])

    def test_meta_round_trips_and_lists(self):
        entry_id = self.library.new_id()
        self.library.create(entry_id, {"images": []})
        self.library.add_meta(entry_id, {"outputs": [{"aspect": "9:16"}],
                                         "created_at": "2026-12-20T10:00:00"})
        self.library.add_meta(entry_id, {"images": 2})
        meta = self.library.meta(entry_id)
        self.assertEqual(meta["images"], 2)
        self.assertEqual(meta["outputs"][0]["aspect"], "9:16")
        listed = self.library.list()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], entry_id)

    def test_get_includes_the_shot_list(self):
        entry_id = self.library.new_id()
        self.library.create(entry_id, {"images": ["x.jpg"]})
        entry = self.library.get(entry_id)
        self.assertEqual(entry["shotlist"]["images"], ["x.jpg"])

    def test_missing_entry_returns_none(self):
        self.assertIsNone(self.library.get("20260101-000000-abcdef"))

    def test_remove(self):
        entry_id = self.library.new_id()
        self.library.create(entry_id, {})
        self.assertTrue(self.library.remove(entry_id))
        self.assertFalse(self.library.remove(entry_id))

    def test_media_path_rejects_traversal(self):
        entry_id = self.library.new_id()
        self.library.create(entry_id, {})
        with self.assertRaises(ValueError):
            self.library.media_path(entry_id, "../shotlist.json")
        with self.assertRaises(ValueError):
            self.library.media_path("../../etc", "passwd")
        with self.assertRaises(FileNotFoundError):
            self.library.media_path(entry_id, "nothing.mp4")

    def test_media_path_finds_a_real_file(self):
        entry_id = self.library.new_id()
        folder = self.library.create(entry_id, {})
        (folder / "video.mp4").write_bytes(b"not really a video")
        self.assertTrue(self.library.media_path(entry_id, "video.mp4").exists())

    def test_sources_are_sorted(self):
        entry_id = self.library.new_id()
        folder = self.library.create(entry_id, {})
        (folder / "source" / "02.jpg").write_bytes(b"x")
        (folder / "source" / "01.jpg").write_bytes(b"x")
        self.assertEqual([p.name for p in self.library.sources(entry_id)], ["01.jpg", "02.jpg"])


if __name__ == "__main__":
    unittest.main()
