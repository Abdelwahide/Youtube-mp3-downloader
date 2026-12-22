"""Automated unit and Flask API tests for YouTube MP3 Downloader."""

import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import downloader
from app import app


class DownloaderUnitTests(unittest.TestCase):
    def test_valid_youtube_urls(self):
        valid = [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ?si=abc123",
            "https://www.youtube.com/shorts/abc123XYZ",
            "https://m.youtube.com/shorts/abc123XYZ",
            "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://youtube.com/live/abc123XYZ",
            "https://www.youtube.com/embed/dQw4w9WgXcQ",
            "youtube.com/watch?v=dQw4w9WgXcQ",
        ]
        for u in valid:
            self.assertTrue(downloader.is_valid_youtube_url(u), f"Expected valid: {u}")

    def test_invalid_youtube_urls(self):
        invalid = [
            "",
            "   ",
            "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
            "https://example.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube.com/watch?v=bad",
            "https://www.youtube.com/playlist?list=PL123",
            "not a url",
        ]
        for u in invalid:
            self.assertFalse(downloader.is_valid_youtube_url(u), f"Expected invalid: {u}")

    def test_normalize_youtube_url(self):
        self.assertEqual(
            downloader.normalize_youtube_url(
                "https://www.youtube.com/watch?v=0ePN4iwL9wQ&list=RD0ePN4iwL9wQ&start_radio=1"
            ),
            "https://www.youtube.com/watch?v=0ePN4iwL9wQ",
        )
        self.assertEqual(
            downloader.normalize_youtube_url("https://youtu.be/6nnzfM4pi1Q?si=VUGAJ4aUKkQ"),
            "https://www.youtube.com/watch?v=6nnzfM4pi1Q",
        )

    def test_clean_error_message(self):
        raw = "\x1b[0;31mERROR:\x1b[0m [youtube] 0ePN4iwL9wQ: Sign in to confirm you're not a bot."
        cleaned = downloader._clean_error_message(raw)
        self.assertNotIn("\x1b", cleaned)
        self.assertIn("cookies.txt", cleaned)

    def test_validate_cookies_content(self):
        ok, _ = downloader.validate_cookies_content(
            "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1800000000\tSID\tabc\n"
        )
        self.assertTrue(ok)

        bad_empty, _ = downloader.validate_cookies_content("   ")
        self.assertFalse(bad_empty)

        bad_fmt, _ = downloader.validate_cookies_content("just random text without tabs")
        self.assertFalse(bad_fmt)


class FlaskApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_index_and_check(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"qualitySelect", r.data)

        r = self.client.get("/api/check")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        for key in ("ffmpeg", "deno", "yt_dlp_version", "output_dir", "has_cookies_file", "qualities"):
            self.assertIn(key, data)

    def test_download_rejects_invalid_url(self):
        r = self.client.post("/api/download", json={"url": "https://example.com/bad"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.get_json())

    def test_cookies_upload_validation_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_cookies = os.path.join(tmp, "cookies.txt")
            with patch("app.DEFAULT_COOKIES_FILE", fake_cookies):
                # Reject invalid format
                r_bad = self.client.post(
                    "/api/cookies",
                    data={"file": (io.BytesIO(b"not netscape format"), "cookies.txt")},
                    content_type="multipart/form-data",
                )
                self.assertEqual(r_bad.status_code, 400)

                # Accept valid Netscape format
                valid_bytes = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1800000000\tSID\tabc\n"
                r_ok = self.client.post(
                    "/api/cookies",
                    data={"file": (io.BytesIO(valid_bytes), "cookies.txt")},
                    content_type="multipart/form-data",
                )
                self.assertEqual(r_ok.status_code, 200)
                self.assertTrue(os.path.isfile(fake_cookies))

                # Delete
                r_del = self.client.delete("/api/cookies")
                self.assertEqual(r_del.status_code, 200)
                self.assertFalse(os.path.isfile(fake_cookies))

    def test_library_and_path_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = os.path.join(tmp, "track.mp3")
            with open(sample, "wb") as f:
                f.write(b"ID3test")

            with patch("app.DEFAULT_OUTPUT_DIR", tmp):
                r = self.client.get("/api/library")
                self.assertEqual(r.status_code, 200)
                files = r.get_json()["files"]
                self.assertEqual(len(files), 1)
                self.assertEqual(files[0]["name"], "track.mp3")

                r_dl = self.client.get("/api/library/file/track.mp3")
                self.assertEqual(r_dl.status_code, 200)
                r_dl.close()

                r_trav = self.client.get("/api/library/file/..%2Fapp.py")
                self.assertEqual(r_trav.status_code, 404)

    def test_cancel_missing_task(self):
        r = self.client.post("/api/cancel/nonexistent")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
