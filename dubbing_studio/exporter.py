from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


QUALITY_BITRATES = {"high": "128k", "standard": "96k", "small": "64k"}


def find_ffmpeg() -> str | None:
    if getattr(sys, "frozen", False):
        bundled = Path(sys._MEIPASS) / "ffmpeg" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if bundled.is_file():
            return str(bundled)
    configured = os.environ.get("FFMPEG_PATH")
    candidates = [configured] if configured else []
    candidates.extend([shutil.which("ffmpeg"), shutil.which("ffmpeg.exe")])
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    return None


def _video_has_audio(ffmpeg: str, video: Path) -> bool:
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(video)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    probe_output = (result.stderr or "") + (result.stdout or "")
    if "Video:" not in probe_output:
        raise RuntimeError(f"无法读取视频信息：{probe_output[-1000:]}")
    return "Audio:" in probe_output


def _run(command: list[str], output: Path, label: str, timeout: int = 180) -> None:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode or not output.is_file() or output.stat().st_size < 1000:
        detail = (result.stderr or "")[-2500:].strip() or (result.stdout or "")[-2500:].strip()
        raise RuntimeError(f"{label}失败：{detail or '没有生成有效的视频文件'}")


def export_group(
    ffmpeg: str,
    video: str | Path,
    takes: list[tuple[str | Path, float]],
    output: str | Path,
    audio_bitrate: str,
    gain: float,
) -> None:
    video_path, output_path = Path(video), Path(output)
    if not video_path.is_file():
        raise RuntimeError(f"视频文件不存在：{video_path}")
    if video_path.resolve() == output_path.resolve():
        raise RuntimeError("导出文件不能覆盖视频源")
    usable_takes = [(Path(path), max(0.0, float(start))) for path, start in takes if Path(path).is_file()]
    if not usable_takes:
        raise RuntimeError("当前组没有可用录音")

    has_audio = _video_has_audio(ffmpeg, video_path)
    arguments = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_path)]
    for path, _ in usable_takes:
        arguments.extend(["-i", str(path)])

    graph: list[str] = []
    mix_inputs: list[str] = []
    if has_audio:
        graph.append("[0:a:0]volume=0.9[background]")
        mix_inputs.append("[background]")
    for index, (_, start) in enumerate(usable_takes, start=1):
        delay = round(start * 1000)
        graph.append(
            f"[{index}:a:0]adelay=delays={delay}:all=1,"
            f"highpass=f=100,lowpass=f=8000,"
            f"equalizer=f=2800:width_type=q:width=1:g=4,"
            f"acompressor=threshold=-20dB:ratio=4:knee=14dB:attack=6:release=180,"
            f"volume={max(1.0, min(4.0, float(gain))):.2f}[voice{index}]"
        )
        mix_inputs.append(f"[voice{index}]")
    graph.append(
        "".join(mix_inputs)
        + f"amix=inputs={len(mix_inputs)}:duration=longest:dropout_transition=0,"
        "alimiter=limit=0.98,apad[out]"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix=f".{output_path.stem}-",
        suffix=output_path.suffix or ".mp4",
        dir=output_path.parent,
        delete=False,
    ) as temporary_file:
        temporary_output = Path(temporary_file.name)
    arguments.extend(
        [
            "-filter_complex",
            ";".join(graph),
            "-map",
            "0:v:0",
            "-map",
            "[out]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            audio_bitrate,
            "-movflags",
            "+faststart",
            "-shortest",
            str(temporary_output),
        ]
    )
    try:
        _run(arguments, temporary_output, "视频合成")
        os.replace(temporary_output, output_path)
    finally:
        temporary_output.unlink(missing_ok=True)


def export_groups(
    ffmpeg: str,
    video: str | Path,
    groups: list[tuple[str, list[tuple[str | Path, float]]]],
    output: str | Path,
    audio_bitrate: str,
    gain: float,
) -> None:
    if not groups:
        raise RuntimeError("没有可导出的组")
    output_path = Path(output)
    if Path(video).resolve() == output_path.resolve():
        raise RuntimeError("导出文件不能覆盖视频源")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dubbing-export-") as directory:
        temporary = Path(directory)
        segments = []
        for index, (_, takes) in enumerate(groups):
            segment = temporary / f"segment-{index:03d}.mp4"
            export_group(ffmpeg, video, takes, segment, audio_bitrate, gain)
            segments.append(segment)
        concat_list = temporary / "segments.txt"
        concat_list.write_text(
            "".join(f"file '{path.as_posix().replace(chr(39), chr(92) + chr(39))}'\n" for path in segments),
            encoding="utf-8",
        )
        with tempfile.NamedTemporaryFile(
            prefix=f".{output_path.stem}-",
            suffix=output_path.suffix or ".mp4",
            dir=output_path.parent,
            delete=False,
        ) as temporary_file:
            temporary_output = Path(temporary_file.name)
        try:
            _run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_list),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(temporary_output),
                ],
                temporary_output,
                "合辑拼接",
            )
            os.replace(temporary_output, output_path)
        finally:
            temporary_output.unlink(missing_ok=True)
