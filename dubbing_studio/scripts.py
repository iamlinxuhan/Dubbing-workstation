from __future__ import annotations

import html
import re

from .models import Line


_TIMESTAMP = re.compile(
    r"(?P<hours>\d{1,2}:)?(?P<minutes>\d{1,2}):(?P<seconds>\d{2})(?:[,.](?P<millis>\d{1,3}))?"
)
_SPEAKER = re.compile(r"^\s*([^:：]{1,40})[:：]\s*(.+)$")


def format_time(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def parse_time(value: str) -> float:
    match = _TIMESTAMP.fullmatch(value.strip())
    if not match:
        raise ValueError(f"无法识别时间：{value}")
    hours = int((match.group("hours") or "0:")[:-1])
    minutes = int(match.group("minutes"))
    seconds = int(match.group("seconds"))
    millis = (match.group("millis") or "0").ljust(3, "0")
    if minutes >= 60 or seconds >= 60:
        raise ValueError(f"时间超出范围：{value}")
    return hours * 3600 + minutes * 60 + seconds + int(millis) / 1000


def _speaker_and_text(text: str) -> tuple[str, str]:
    match = _SPEAKER.match(text)
    return (match.group(1).strip(), match.group(2).strip()) if match else ("", text.strip())


def parse_srt(text: str) -> list[Line]:
    normalized = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", normalized.strip())
    lines: list[Line] = []
    for block in blocks:
        entries = [item.strip() for item in block.split("\n") if item.strip()]
        timing_index = next((i for i, item in enumerate(entries) if "-->" in item), None)
        if timing_index is None:
            continue
        start_raw, end_raw = entries[timing_index].split("-->", 1)
        start = parse_time(start_raw.strip().split()[0])
        end = parse_time(end_raw.strip().split()[0])
        text_content = " ".join(entries[timing_index + 1 :])
        text_content = html.unescape(re.sub(r"<[^>]*>", "", text_content)).strip()
        if not text_content:
            continue
        if end <= start:
            raise ValueError(f"字幕结束时间必须晚于开始时间：{text_content}")
        speaker, spoken = _speaker_and_text(text_content)
        lines.append(Line.create(start, end, speaker, spoken))
    if not lines:
        raise ValueError("没有识别到字幕，请确认文件为 SRT 或 VTT 格式")
    return sorted(lines, key=lambda line: line.start)


def parse_simple(text: str, duration: float) -> list[Line]:
    entries = [item.strip() for item in text.splitlines() if item.strip()]
    if not entries:
        raise ValueError("台词不能为空")
    usable_duration = max(float(duration), float(len(entries)))
    step = usable_duration / len(entries)
    result = []
    for index, item in enumerate(entries):
        speaker, spoken = _speaker_and_text(item)
        result.append(Line.create(index * step, (index + 1) * step, speaker, spoken))
    return result


def parse_exact(text: str) -> list[Line]:
    parsed: list[tuple[float, str, str]] = []
    for item in (line.strip() for line in text.splitlines() if line.strip()):
        parts = item.split("|", 2)
        if len(parts) != 3:
            raise ValueError(f"格式错误（应为 开始秒数 | 角色 | 台词）：{item}")
        try:
            start = float(parts[0].strip())
        except ValueError as error:
            raise ValueError(f"秒数不是有效数字：{parts[0].strip()}") from error
        if start < 0:
            raise ValueError("开始时间不能小于 0")
        speaker, spoken = parts[1].strip(), parts[2].strip()
        if not spoken:
            raise ValueError("台词内容不能为空")
        parsed.append((start, speaker, spoken))
    if not parsed:
        raise ValueError("台词不能为空")
    if any(current[0] <= previous[0] for previous, current in zip(parsed, parsed[1:])):
        raise ValueError("精确台本的开始时间必须严格递增")
    return [
        Line.create(start, parsed[index + 1][0] if index + 1 < len(parsed) else start + 4, speaker, spoken)
        for index, (start, speaker, spoken) in enumerate(parsed)
    ]


def lines_to_srt(lines: list[Line]) -> str:
    blocks = []
    for index, line in enumerate(lines, start=1):
        def stamp(value: float) -> str:
            total_ms = round(max(0, value) * 1000)
            hours, remainder = divmod(total_ms, 3_600_000)
            minutes, remainder = divmod(remainder, 60_000)
            seconds, millis = divmod(remainder, 1000)
            return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"

        text = f"{line.speaker}: {line.text}" if line.speaker else line.text
        blocks.append(f"{index}\n{stamp(line.start)} --> {stamp(line.end)}\n{text}")
    return "\n\n".join(blocks)
