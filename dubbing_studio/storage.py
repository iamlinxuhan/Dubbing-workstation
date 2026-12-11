from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QStandardPaths

from .models import ProjectState


class ProjectStore:
    def __init__(self, root: str | Path | None = None) -> None:
        if root is None:
            root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        self.root = Path(root)
        self.takes_dir = self.root / "recordings"
        self.config_path = self.root / "project.json"

    def load(self) -> ProjectState:
        if not self.config_path.is_file():
            return ProjectState()
        try:
            value = json.loads(self.config_path.read_text(encoding="utf-8"))
            state = ProjectState.from_dict(value)
            recordings_root = self.takes_dir.resolve()
            for path in state.takes.values():
                try:
                    Path(path).resolve().relative_to(recordings_root)
                except ValueError as error:
                    raise ValueError("录音路径必须位于工作台的本地录音目录中") from error
            return state
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise RuntimeError(f"无法读取本地项目设置：{error}") from error

    def save(self, state: ProjectState) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state.to_dict(), ensure_ascii=False, indent=2)
        descriptor, temporary = tempfile.mkstemp(prefix="project-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.config_path)
        except OSError:
            Path(temporary).unlink(missing_ok=True)
            raise

    def recording_path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        self.takes_dir.mkdir(parents=True, exist_ok=True)
        return self.takes_dir / f"{digest}.wav"

    def remove_recording(self, path: str) -> None:
        try:
            recording = Path(path).resolve()
            recording.relative_to(self.takes_dir.resolve())
            recording.unlink(missing_ok=True)
        except ValueError as error:
            raise RuntimeError("拒绝删除本地录音目录以外的文件") from error
        except OSError as error:
            raise RuntimeError(f"无法删除录音文件 {path}：{error}") from error
