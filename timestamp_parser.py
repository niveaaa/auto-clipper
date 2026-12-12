"""Timestamp parsing and validation for FFmpeg Batch Video Clipper."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

_MM_SS_RE = re.compile(r"^(\d+):(\d{2})(?:\.(\d+))?$")
_HH_MM_SS_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})(?:\.(\d+))?$")

_DURATION_EPSILON = 1e-6


@dataclass(frozen=True)
class ClipSegment:
    """A validated clip time range extracted from the timestamps file."""

    line_number: int
    start_seconds: float
    end_seconds: float
    raw_line: str

    @property
    def duration(self) -> float:
        """Return clip duration in seconds."""
        return self.end_seconds - self.start_seconds

    @property
    def start_ffmpeg(self) -> str:
        """Return start timestamp formatted as HH:MM:SS(.frac) for FFmpeg."""
        return format_timestamp(self.start_seconds, force_hours=True)

    @property
    def start_display(self) -> str:
        """Return start timestamp formatted cleanly for terminal output."""
        return format_timestamp(self.start_seconds, force_hours=self.end_seconds >= 3600)

    @property
    def end_display(self) -> str:
        """Return end timestamp formatted cleanly for terminal output."""
        return format_timestamp(self.end_seconds, force_hours=self.end_seconds >= 3600)

    @property
    def duration_ffmpeg(self) -> str:
        """Return duration formatted cleanly for FFmpeg -t."""
        return format_duration(self.duration)


@dataclass(frozen=True)
class TimestampError:
    """Represents an invalid line encountered while parsing timestamps."""

    line_number: int
    raw_line: str
    reason: str


@dataclass(frozen=True)
class ParseResult:
    """Result of parsing and validating a timestamp file."""

    segments: list[ClipSegment]
    errors: list[TimestampError]


def parse_timestamp(value: str) -> float:
    """Parse an MM:SS or HH:MM:SS timestamp string into total seconds.

    Optional fractional seconds (e.g., ``03:36.5``) are also accepted.
    Raises ``ValueError`` if the format or numeric bounds are invalid.
    """
    text = value.strip()
    if not text:
        raise ValueError("Empty timestamp")

    hh_match = _HH_MM_SS_RE.match(text)
    if hh_match:
        hours_str, minutes_str, seconds_str, frac_str = hh_match.groups()
        hours = int(hours_str)
        minutes = int(minutes_str)
        seconds = int(seconds_str)
        if minutes >= 60:
            raise ValueError(f"Minutes out of range (00-59) in '{text}'")
        if seconds >= 60:
            raise ValueError(f"Seconds out of range (00-59) in '{text}'")
        frac = float(f"0.{frac_str}") if frac_str else 0.0
        return hours * 3600 + minutes * 60 + seconds + frac

    mm_match = _MM_SS_RE.match(text)
    if mm_match:
        minutes_str, seconds_str, frac_str = mm_match.groups()
        minutes = int(minutes_str)
        seconds = int(seconds_str)
        if seconds >= 60:
            raise ValueError(f"Seconds out of range (00-59) in '{text}'")
        frac = float(f"0.{frac_str}") if frac_str else 0.0
        return minutes * 60 + seconds + frac

    raise ValueError(
        f"Invalid timestamp format '{text}' (expected MM:SS or HH:MM:SS)"
    )


def format_timestamp(seconds: float, force_hours: bool = False) -> str:
    """Format seconds as MM:SS or HH:MM:SS (with optional fractional part)."""
    if seconds < 0:
        raise ValueError(f"Timestamp cannot be negative: {seconds}")

    # Round to milliseconds to avoid float representation artifacts like .4999999
    total_ms = round(seconds * 1000)
    ms = total_ms % 1000
    total_secs = total_ms // 1000

    hours = total_secs // 3600
    minutes = (total_secs % 3600) // 60
    secs = total_secs % 60

    if force_hours or hours > 0:
        base = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    else:
        base = f"{minutes:02d}:{secs:02d}"

    if ms:
        frac_str = f"{ms:03d}".rstrip("0")
        return f"{base}.{frac_str}"
    return base


def format_duration(seconds: float) -> str:
    """Format duration in seconds cleanly for FFmpeg's -t argument."""
    total_ms = round(seconds * 1000)
    if total_ms % 1000 == 0:
        return str(total_ms // 1000)
    return f"{total_ms / 1000:.3f}".rstrip("0").rstrip(".")


def parse_timestamp_file(
    path: Path,
    video_duration: float | None = None,
) -> ParseResult:
    """Parse and validate a timestamp file against optional video duration.

    Supports:
    - ``MM:SS - MM:SS`` and ``HH:MM:SS - HH:MM:SS`` ranges
    - Empty lines and leading/trailing whitespace
    - Comment lines starting with ``#``

    Invalid lines are collected in ``ParseResult.errors`` so valid entries can
    still be processed.
    """
    segments: list[ClipSegment] = []
    errors: list[TimestampError] = []

    content = path.read_text(encoding="utf-8")
    for line_number, raw_line in enumerate(content.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        parts = stripped.split("-")
        if len(parts) != 2:
            errors.append(
                TimestampError(
                    line_number=line_number,
                    raw_line=raw_line,
                    reason="Expected '<start> - <end>' range",
                )
            )
            continue

        start_raw, end_raw = parts[0].strip(), parts[1].strip()
        try:
            start_seconds = parse_timestamp(start_raw)
            end_seconds = parse_timestamp(end_raw)
        except ValueError as exc:
            errors.append(
                TimestampError(
                    line_number=line_number,
                    raw_line=raw_line,
                    reason=str(exc),
                )
            )
            continue

        if end_seconds <= start_seconds:
            errors.append(
                TimestampError(
                    line_number=line_number,
                    raw_line=raw_line,
                    reason=(
                        f"End timestamp ({format_timestamp(end_seconds)}) must be "
                        f"greater than start timestamp ({format_timestamp(start_seconds)})"
                    ),
                )
            )
            continue

        if video_duration is not None:
            if start_seconds >= video_duration - _DURATION_EPSILON:
                errors.append(
                    TimestampError(
                        line_number=line_number,
                        raw_line=raw_line,
                        reason=(
                            f"Start timestamp ({format_timestamp(start_seconds)}) is at or "
                            f"beyond video duration ({format_timestamp(video_duration)})"
                        ),
                    )
                )
                continue

            if end_seconds > video_duration + _DURATION_EPSILON:
                errors.append(
                    TimestampError(
                        line_number=line_number,
                        raw_line=raw_line,
                        reason=(
                            f"End timestamp ({format_timestamp(end_seconds)}) exceeds "
                            f"video duration ({format_timestamp(video_duration)})"
                        ),
                    )
                )
                continue

        segments.append(
            ClipSegment(
                line_number=line_number,
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                raw_line=raw_line,
            )
        )

    return ParseResult(segments=segments, errors=errors)
