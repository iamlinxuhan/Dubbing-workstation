import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dubbing_studio.exporter import _run, _video_has_audio


class ExporterTests(unittest.TestCase):
    def test_video_probe_tolerates_missing_stdout_or_stderr(self):
        with patch(
            "dubbing_studio.exporter.subprocess.run",
            return_value=SimpleNamespace(stderr=None, stdout="Video: h264", returncode=1),
        ):
            self.assertFalse(_video_has_audio("ffmpeg", Path("video.mp4")))

        with patch(
            "dubbing_studio.exporter.subprocess.run",
            return_value=SimpleNamespace(stderr="Video: h264\nAudio: aac", stdout=None, returncode=1),
        ):
            self.assertTrue(_video_has_audio("ffmpeg", Path("video.mp4")))

    def test_failed_ffmpeg_call_reports_runtime_error_when_both_outputs_are_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "missing.mp4"
            with patch(
                "dubbing_studio.exporter.subprocess.run",
                return_value=SimpleNamespace(stderr=None, stdout=None, returncode=1),
            ):
                with self.assertRaisesRegex(RuntimeError, "没有生成有效的视频文件"):
                    _run(["ffmpeg"], output, "视频合成")


if __name__ == "__main__":
    unittest.main()
