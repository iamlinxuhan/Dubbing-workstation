import tempfile
import unittest

from dubbing_studio.models import Line, ProjectState, take_key
from dubbing_studio.storage import ProjectStore


class ProjectStoreTests(unittest.TestCase):
    def test_project_round_trip_keeps_groups_lines_and_take_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(directory)
            recording = store.recording_path(take_key("group-1", "line-1"))
            recording.write_bytes(b"wav")
            state = ProjectState(
                title="课堂配音",
                lines=[Line.create(1, 3, "Mia", "Hello")],
                videos={"full": "/videos/silent.mp4"},
                takes={take_key("group-1", "line-1"): str(recording)},
            )
            store.save(state)
            restored = store.load()

        self.assertEqual(restored.title, "课堂配音")
        self.assertEqual(restored.lines[0].text, "Hello")
        self.assertEqual(restored.videos["full"], "/videos/silent.mp4")
        self.assertEqual(restored.takes[take_key("group-1", "line-1")], str(recording))

    def test_invalid_line_times_in_saved_project_raise_clear_error(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(directory)
            store.config_path.parent.mkdir(parents=True, exist_ok=True)
            store.config_path.write_text(
                '{"lines":[{"id":"bad","start":4,"end":2,"text":"invalid"}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "无法读取本地项目设置"):
                store.load()

    def test_external_take_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(directory)
            store.config_path.parent.mkdir(parents=True, exist_ok=True)
            store.config_path.write_text(
                '{"takes":{"group-1::line-1":"/tmp/not-a-recording.wav"}}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "录音路径必须位于"):
                store.load()

    def test_free_recording_mode_is_valid_for_projects_without_a_script(self):
        state = ProjectState.from_dict({"mode": "free"})
        self.assertEqual(state.mode, "free")
        restored = ProjectState.from_dict(state.to_dict())
        self.assertEqual(restored.mode, "free")


if __name__ == "__main__":
    unittest.main()
