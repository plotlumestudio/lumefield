import json
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from lumefield.library import Library
from lumefield.server import build_server
from tests.helpers import make_test_image, multipart


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="lumefield-api-"))
        cls.server = build_server("127.0.0.1", 0, Library(cls.home))
        cls.port = cls.server.server_address[1]
        cls.base = "http://127.0.0.1:%d" % cls.port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.image = make_test_image(cls.home / "a.jpg")
        cls.other = make_test_image(cls.home / "b.jpg", 240, 320)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.home, ignore_errors=True)

    # --- helpers -----------------------------------------------------------

    def request(self, path, method="GET", body=None, headers=None):
        request = urllib.request.Request(self.base + path, data=body, method=method,
                                         headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as error:
            return error.code, error.read(), dict(error.headers)

    def wait_for_job(self, job_id, timeout=90):
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, body, _ = self.request("/api/job/" + job_id)
            self.assertEqual(status, 200)
            job = json.loads(body)["job"]
            if job["state"] in ("done", "error"):
                return job
            time.sleep(0.2)
        raise AssertionError("job did not finish")

    def start_render(self, files, settings):
        boundary = "----lumefieldapitest"
        body = b""
        for path in files:
            body += ("--%s\r\nContent-Disposition: form-data; name=\"images\"; "
                     "filename=\"%s\"\r\nContent-Type: image/jpeg\r\n\r\n"
                     % (boundary, path.name)).encode()
            body += path.read_bytes() + b"\r\n"
        body += ("--%s\r\nContent-Disposition: form-data; name=\"settings\"\r\n\r\n%s\r\n"
                 "--%s--\r\n" % (boundary, json.dumps(settings), boundary)).encode()
        status, payload, _ = self.request(
            "/api/render", "POST", body,
            {"Content-Type": "multipart/form-data; boundary=" + boundary})
        return status, json.loads(payload)

    # --- tests -------------------------------------------------------------

    def test_index_is_served(self):
        status, body, headers = self.request("/")
        self.assertEqual(status, 200)
        text = body.decode()
        self.assertIn("Lumefield", text)
        self.assertIn("/static/app.js", text)
        self.assertIn("text/html", headers.get("Content-Type", ""))

    def test_static_files_are_served(self):
        status, body, headers = self.request("/static/styles.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers.get("Content-Type", ""))
        self.assertIn(b"--accent", body)

    def test_static_traversal_is_blocked(self):
        status, _, _ = self.request("/static/../lumefield/server.py")
        self.assertEqual(status, 404)

    def test_health(self):
        status, body, _ = self.request("/api/health")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["ffmpeg"].endswith("ffmpeg"))

    def test_moves_endpoint(self):
        status, body, _ = self.request("/api/moves")
        payload = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["moves"]), 9)
        self.assertEqual(set(payload["aspects"]), {"9:16", "16:9", "4:5", "1:1"})
        self.assertEqual(payload["limits"]["images"], 12)

    def test_examples_endpoint_and_files(self):
        status, body, _ = self.request("/api/examples")
        examples = json.loads(body)["examples"]
        self.assertEqual(status, 200)
        self.assertEqual(len(examples), 5)
        status, data, headers = self.request(examples[0]["url"])
        self.assertEqual(status, 200)
        self.assertIn("image", headers.get("Content-Type", ""))
        self.assertGreater(len(data), 1000)

    def test_render_end_to_end(self):
        status, payload = self.start_render(
            [self.image, self.other],
            {"aspects": ["9:16"], "seconds": 1, "xfade": 0.3, "height": 240})
        self.assertEqual(status, 202, payload)
        job = self.wait_for_job(payload["job"]["id"])
        self.assertEqual(job["state"], "done", job.get("error"))
        output = job["result"]["outputs"][0]
        self.assertEqual(output["aspect"], "9:16")
        self.assertEqual(output["height"], 426)
        self.assertAlmostEqual(output["duration"], 1.7, delta=0.3)

        status, data, headers = self.request(output["url"])
        self.assertEqual(status, 200)
        self.assertEqual(data[4:8], b"ftyp")
        self.assertGreater(len(data), 5000)

        status, body, _ = self.request("/api/library")
        entries = json.loads(body)["entries"]
        self.assertGreaterEqual(len(entries), 1)
        self.assertIn(payload["entry_id"], [entry["id"] for entry in entries])

    def test_range_request(self):
        status, payload = self.start_render([self.image],
                                            {"aspects": ["1:1"], "seconds": 1, "height": 240})
        job = self.wait_for_job(payload["job"]["id"])
        url = job["result"]["outputs"][0]["url"]
        status, data, headers = self.request(url, headers={"Range": "bytes=0-99"})
        self.assertEqual(status, 206)
        self.assertEqual(len(data), 100)
        self.assertIn("bytes 0-99/", headers.get("Content-Range", ""))

    def test_render_again_in_another_shape(self):
        status, payload = self.start_render([self.image],
                                            {"aspects": ["9:16"], "seconds": 1, "height": 240})
        self.wait_for_job(payload["job"]["id"])
        body = json.dumps({"aspects": ["16:9"], "seconds": 1, "height": 240}).encode()
        status, response, _ = self.request(
            "/api/library/%s/render" % payload["entry_id"], "POST", body,
            {"Content-Type": "application/json"})
        self.assertEqual(status, 202)
        job = self.wait_for_job(json.loads(response)["job"]["id"])
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(job["result"]["outputs"][0]["aspect"], "16:9")
        self.assertEqual(job["result"]["outputs"][0]["width"], 426)

    def test_delete_a_render(self):
        status, payload = self.start_render([self.image],
                                            {"aspects": ["1:1"], "seconds": 1, "height": 240})
        self.wait_for_job(payload["job"]["id"])
        status, body, _ = self.request("/api/library/" + payload["entry_id"], "DELETE")
        self.assertEqual(status, 200)
        status, _, _ = self.request("/api/library/" + payload["entry_id"])
        self.assertEqual(status, 404)

    def test_no_images_is_refused(self):
        body, content_type = multipart(fields={"settings": "{}"}, files={})
        status, payload, _ = self.request("/api/render", "POST", body,
                                          {"Content-Type": content_type})
        self.assertEqual(status, 400)
        self.assertIn("at least one photo", json.loads(payload)["error"])

    def test_bad_settings_json_is_refused(self):
        body, content_type = multipart(fields={"settings": "not json"},
                                       files={"images": ("a.jpg", self.image.read_bytes())})
        status, payload, _ = self.request("/api/render", "POST", body,
                                          {"Content-Type": content_type})
        self.assertEqual(status, 400)

    def test_unsupported_file_type_is_refused(self):
        body, content_type = multipart(fields={"settings": "{}"},
                                       files={"images": ("a.gif", b"GIF89a")})
        status, payload, _ = self.request("/api/render", "POST", body,
                                          {"Content-Type": content_type})
        self.assertEqual(status, 400)
        self.assertIn("unsupported", json.loads(payload)["error"])

    def test_non_image_bytes_are_refused(self):
        body, content_type = multipart(fields={"settings": "{}"},
                                       files={"images": ("a.jpg", b"not an image at all")})
        status, payload, _ = self.request("/api/render", "POST", body,
                                          {"Content-Type": content_type})
        self.assertEqual(status, 400)

    def test_plain_post_is_refused(self):
        status, payload, _ = self.request("/api/render", "POST", b"{}",
                                          {"Content-Type": "application/json"})
        self.assertEqual(status, 400)

    def test_unknown_job_and_entry(self):
        status, _, _ = self.request("/api/job/job-nope")
        self.assertEqual(status, 404)
        status, _, _ = self.request("/api/library/20260101-000000-abcdef")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
