from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
import uuid


@dataclass
class Line:
    id: str
    start: float
    end: float
    speaker: str
    text: str

    @classmethod
    def create(cls, start: float, end: float, speaker: str, text: str) -> Line:
        line = cls(uuid.uuid4().hex, float(start), float(end), speaker.strip(), text.strip())
        if not math.isfinite(line.start) or not math.isfinite(line.end):
            raise ValueError("台词时间必须是有效数字")
        if line.start < 0 or line.end <= line.start or not line.text:
            raise ValueError("台词需要非负开始时间、有效结束时间和非空文本")
        return line

    @classmethod
    def from_dict(cls, value: dict) -> Line:
        line = cls(
            id=str(value.get("id") or uuid.uuid4().hex),
            start=float(value["start"]),
            end=float(value["end"]),
            speaker=str(value.get("speaker", "")).strip(),
            text=str(value.get("text", "")).strip(),
        )
        if not math.isfinite(line.start) or not math.isfinite(line.end):
            raise ValueError("台词时间必须是有效数字")
        if line.start < 0 or line.end <= line.start or not line.text:
            raise ValueError("台词需要非负开始时间、有效结束时间和非空文本")
        return line


@dataclass
class Group:
    id: str
    name: str

    @classmethod
    def create(cls, name: str) -> Group:
        return cls(uuid.uuid4().hex, name.strip())


def default_groups() -> list[Group]:
    return [Group(f"group-{index}", f"第{index}组") for index in range(1, 4)]


@dataclass
class ProjectState:
    title: str = "配音工作台"
    lines: list[Line] = field(default_factory=list)
    groups: list[Group] = field(default_factory=default_groups)
    current_group: str = "group-1"
    mode: str = "free"
    version: str = "full"
    gain: float = 2.2
    quality: str = "standard"
    videos: dict[str, str] = field(default_factory=dict)
    takes: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "lines": [asdict(line) for line in self.lines],
            "groups": [asdict(group) for group in self.groups],
            "current_group": self.current_group,
            "mode": self.mode,
            "version": self.version,
            "gain": self.gain,
            "quality": self.quality,
            "videos": self.videos,
            "takes": self.takes,
        }

    @classmethod
    def from_dict(cls, value: dict) -> ProjectState:
        lines = [Line.from_dict(line) for line in value.get("lines", [])]
        groups = [
            Group(str(group["id"]), str(group["name"]).strip())
            for group in value.get("groups", [])
            if group.get("id") and str(group.get("name", "")).strip()
        ]
        if not groups:
            groups = default_groups()
        current_group = str(value.get("current_group", groups[0].id))
        if current_group not in {group.id for group in groups}:
            current_group = groups[0].id
        mode = value.get("mode", "line")
        version = value.get("version", "full")
        quality = value.get("quality", "standard")
        gain = float(value.get("gain", 2.2))
        if mode not in {"line", "full", "free"}:
            mode = "free" if not lines else "line"
        if version not in {"full", "partial", "original"}:
            version = "full"
        if quality not in {"high", "standard", "small"}:
            quality = "standard"
        if not math.isfinite(gain):
            gain = 2.2
        return cls(
            title=str(value.get("title") or "配音工作台"),
            lines=lines,
            groups=groups,
            current_group=current_group,
            mode=mode,
            version=version,
            gain=max(1.0, min(4.0, gain)),
            quality=quality,
            videos={
                key: str(path)
                for key, path in value.get("videos", {}).items()
                if key in {"full", "partial", "original"} and path
            },
            takes={str(key): str(path) for key, path in value.get("takes", {}).items() if path},
        )


def take_key(group_id: str, line_id: str | None) -> str:
    return f"{group_id}::{line_id or 'full'}"


def ordered_lines(lines: list[Line]) -> list[Line]:
    speakers: dict[str, list[Line]] = {}
    for line in lines:
        speakers.setdefault(line.speaker or "未标注", []).append(line)
    return [line for grouped in speakers.values() for line in grouped]
