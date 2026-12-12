"""FFmpeg and FFprobe subprocess wrappers for lossless stream-copy clipping."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess


class FFmpegError(Exception):
    """Raised when FFmpeg/FFprobe is unavailable or fails on an input file."""


@dataclass(frozen=True)
class MediaInfo:
    """Metadata extracted from an input video via ffprobe."""

    duration: float | None
    has_video: bool
    has_audio: bool
    stream_count: int
    format_name: str | None


@dataclass(frozen=True)
class ClipResult:
    """Result of extracting a single video segment with FFmpeg."""

    success: bool
    output_path: Path
    error_message: str | None = None
    ffmpeg_output: str = ""


def check_ffmpeg_installed() -> tuple[str, str]:
    """Verify that both ffmpeg and ffprobe are installed and executable.

    Returns a ``(ffmpeg_path, ffprobe_path)`` tuple.
    Raises ``FFmpegError`` if either binary is missing or cannot be run.
    """
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")

    missing = []
    if not ffmpeg_path:
        missing.append("ffmpeg")
    if not ffprobe_path:
        missing.append("ffprobe")

    if missing:
        names = " and ".join(missing)
        raise FFmpegError(
            f"Required tool(s) not found in PATH: {names}. "
            "On Fedora, install FFmpeg via RPM Fusion: sudo dnf install ffmpeg"
        )

    assert ffmpeg_path is not None and ffprobe_path is not None
    for binary in (ffmpeg_path, ffprobe_path):
        try:
            proc = subprocess.run(
                [binary, "-version"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            raise FFmpegError(f"Unable to execute '{binary}': {exc}") from exc

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise FFmpegError(
                f"'{binary}' failed version check (exit {proc.returncode}): {detail}"
            )

    return ffmpeg_path, ffprobe_path


def probe_video(video_path: Path, ffprobe_bin: str = "ffprobe") -> MediaInfo:
    """Inspect an input video with ffprobe to verify readability and duration.

    Raises ``FFmpegError`` if the file is corrupted, unsupported, or contains no
    video/audio streams.
    """
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration,format_name:stream=codec_type,duration",
        "-of",
        "json",
        str(video_path),
    ]

    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise FFmpegError(f"Failed to run ffprobe on '{video_path}': {exc}") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise FFmpegError(
            f"Unsupported or corrupted input file '{video_path.name}': "
            f"{err or f'ffprobe exited with code {proc.returncode}'}"
        )

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise FFmpegError(
            f"Could not parse ffprobe output for '{video_path.name}': {exc}"
        ) from exc

    streams = payload.get("streams") or []
    if not streams:
        raise FFmpegError(
            f"No media streams found in '{video_path.name}'. "
            "The file may be corrupted or not a valid media container."
        )

    codec_types = {s.get("codec_type") for s in streams}
    has_video = "video" in codec_types
    has_audio = "audio" in codec_types
    if not has_video and not has_audio:
        raise FFmpegError(
            f"Input file '{video_path.name}' contains no video or audio streams."
        )

    fmt = payload.get("format") or {}
    duration = _parse_optional_duration(fmt.get("duration"))
    if duration is None:
        stream_durations = [
            d
            for s in streams
            if (d := _parse_optional_duration(s.get("duration"))) is not None
        ]
        if stream_durations:
            duration = max(stream_durations)

    return MediaInfo(
        duration=duration,
        has_video=has_video,
        has_audio=has_audio,
        stream_count=len(streams),
        format_name=fmt.get("format_name"),
    )


def extract_clip(
    input_path: Path,
    output_path: Path,
    start_time: str,
    duration: str,
    overwrite: bool = False,
    ffmpeg_bin: str = "ffmpeg",
) -> ClipResult:
    """Extract a clip using FFmpeg stream copying (-c copy) with no re-encoding.

    Always maps all streams (``-map 0``) and copies streams verbatim
    (``-c copy``). Never falls back to re-encoding.
    """
    existed_before = output_path.exists()
    if existed_before and not overwrite:
        return ClipResult(
            success=False,
            output_path=output_path,
            error_message=(
                f"Output file already exists: {output_path} "
                "(use --overwrite to replace)"
            ),
        )

    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-y" if overwrite else "-n",
        "-ss",
        start_time,
        "-i",
        str(input_path),
        "-t",
        duration,
        "-map",
        "0",
        "-c",
        "copy",
        str(output_path),
    ]

    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return ClipResult(
            success=False,
            output_path=output_path,
            error_message=f"Failed to execute ffmpeg: {exc}",
        )

    combined_output = "\n".join(
        part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip()
    )

    if proc.returncode != 0:
        if not existed_before and output_path.exists():
            try:
                output_path.unlink()
            except OSError:
                pass
        return ClipResult(
            success=False,
            output_path=output_path,
            error_message=_summarize_ffmpeg_error(proc.stderr, proc.returncode),
            ffmpeg_output=combined_output,
        )

    if not output_path.exists() or output_path.stat().st_size == 0:
        if not existed_before and output_path.exists():
            try:
                output_path.unlink()
            except OSError:
                pass
        return ClipResult(
            success=False,
            output_path=output_path,
            error_message="FFmpeg finished but produced an empty or missing output file.",
            ffmpeg_output=combined_output,
        )

    return ClipResult(
        success=True,
        output_path=output_path,
        ffmpeg_output=combined_output,
    )


def _parse_optional_duration(raw: object) -> float | None:
    """Convert ffprobe duration string to a positive float if valid."""
    if raw in (None, "", "N/A"):
        return None
    try:
        val = float(str(raw))
    except ValueError:
        return None
    return val if val > 0 else None


def _summarize_ffmpeg_error(stderr: str | None, returncode: int) -> str:
    """Extract the most informative error lines from FFmpeg stderr."""
    if not stderr:
        return f"FFmpeg exited with status {returncode}"

    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    if not lines:
        return f"FFmpeg exited with status {returncode}"

    # Prefer explicit error lines if present; otherwise return the tail lines.
    error_lines = [
        line
        for line in lines
        if any(
            token in line.lower()
            for token in ("error", "invalid", "failed", "unable", "could not", "no such")
        )
    ]
    selected = error_lines[-3:] if error_lines else lines[-3:]
    return " | ".join(selected)
