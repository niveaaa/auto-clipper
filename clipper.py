#!/usr/bin/env python3
"""FFmpeg Batch Video Clipper CLI.

Extracts multiple segments from a video file using lossless FFmpeg stream
copying (-c copy) with no re-encoding.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

from ffmpeg_handler import FFmpegError, check_ffmpeg_installed, extract_clip, probe_video
from timestamp_parser import ParseResult, TimestampError, parse_timestamp_file


def build_parser() -> argparse.ArgumentParser:
    """Create and configure the command-line argument parser."""
    epilog = (
        "Examples:\n"
        "  python clipper.py input.mp4 timestamps.txt\n"
        "  python clipper.py input.mp4 timestamps.txt --output ./my_clips\n"
        "  python clipper.py input.mp4 timestamps.txt --prefix highlight --overwrite --verbose\n"
    )
    parser = argparse.ArgumentParser(
        prog="clipper.py",
        description=(
            "Batch-extract video clips from a timestamp list using FFmpeg "
            "stream copying (-c copy) without re-encoding."
        ),
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "video",
        type=Path,
        help="Path to the input video file.",
    )
    parser.add_argument(
        "timestamps",
        type=Path,
        help="Path to the text file containing start - end timestamp ranges.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("output"),
        help="Directory where extracted clips will be saved (default: ./output).",
    )
    parser.add_argument(
        "--prefix",
        type=str,
        default="clip",
        help="Filename prefix for extracted clips (default: clip).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing output files if they already exist.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Display detailed FFmpeg output for each clip.",
    )
    return parser


def _validate_prefix(prefix: str) -> str:
    """Ensure the output filename prefix is safe and non-empty."""
    cleaned = prefix.strip()
    if not cleaned:
        raise ValueError("Output prefix cannot be empty.")
    if "/" in cleaned or "\\" in cleaned or cleaned in {".", ".."}:
        raise ValueError(
            f"Invalid output prefix '{prefix}': must be a plain filename prefix without path separators."
        )
    return cleaned


def _format_output_dir(path: Path) -> str:
    """Format output directory path consistently with trailing slash."""
    text = str(path)
    if text in {".", ".."} or not text.startswith(("/", "./", "../")):
        text = f"./{text}"
    return text if text.endswith("/") else f"{text}/"


def _print_timestamp_errors(errors: list[TimestampError]) -> None:
    """Display clear error messages for invalid timestamp lines."""
    if not errors:
        return
    print("Timestamp validation warnings:", file=sys.stderr)
    for err in errors:
        print(
            f"  [Line {err.line_number}] '{err.raw_line.strip()}' -> {err.reason}",
            file=sys.stderr,
        )
    print(file=sys.stderr)


def run_cli(argv: list[str] | None = None) -> int:
    """Parse arguments, validate inputs, extract clips, and print summary."""
    parser = build_parser()
    args = parser.parse_args(argv)

    input_video: Path = args.video
    timestamps_file: Path = args.timestamps
    output_dir: Path = args.output

    try:
        prefix = _validate_prefix(args.prefix)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    try:
        ffmpeg_bin, ffprobe_bin = check_ffmpeg_installed()
    except FFmpegError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if not input_video.exists():
        print(f"Error: Input video not found: {input_video}", file=sys.stderr)
        return 1
    if not input_video.is_file():
        print(f"Error: Input video path is not a file: {input_video}", file=sys.stderr)
        return 1

    if not timestamps_file.exists():
        print(f"Error: Timestamp file not found: {timestamps_file}", file=sys.stderr)
        return 1
    if not timestamps_file.is_file():
        print(f"Error: Timestamp path is not a file: {timestamps_file}", file=sys.stderr)
        return 1

    try:
        media_info = probe_video(input_video, ffprobe_bin=ffprobe_bin)
    except FFmpegError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if media_info.duration is None:
        print(
            f"Warning: Could not determine duration of '{input_video.name}'; "
            "skipping end-of-video range checks.",
            file=sys.stderr,
        )

    try:
        parse_result: ParseResult = parse_timestamp_file(
            timestamps_file,
            video_duration=media_info.duration,
        )
    except (OSError, UnicodeDecodeError) as exc:
        print(
            f"Error: Unable to read timestamp file '{timestamps_file}': {exc}",
            file=sys.stderr,
        )
        return 1

    _print_timestamp_errors(parse_result.errors)

    if not parse_result.segments:
        print("Error: No valid timestamp segments found to process.", file=sys.stderr)
        return 1

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(
            f"Error: Could not create output directory '{output_dir}': {exc}",
            file=sys.stderr,
        )
        return 1

    total = len(parse_result.segments)
    ext = input_video.suffix or ".mp4"

    print("Video Clipper")
    print("------------------------------")
    print(f"Input: {input_video.name}")
    print(f"Clips found: {total}")
    if parse_result.errors:
        print(f"Invalid lines skipped: {len(parse_result.errors)}")
    print()

    start_time = time.monotonic()
    successful = 0
    failed = 0

    for idx, segment in enumerate(parse_result.segments, start=1):
        output_path = output_dir / f"{prefix}_{idx:03d}{ext}"
        progress_label = (
            f"[{idx}/{total}] Extracting "
            f"{segment.start_display} - {segment.end_display}"
        )

        if args.verbose:
            print(f"{progress_label} -> {output_path}", flush=True)
        else:
            print(f"{progress_label} ... ", end="", flush=True)

        result = extract_clip(
            input_path=input_video,
            output_path=output_path,
            start_time=segment.start_ffmpeg,
            duration=segment.duration_ffmpeg,
            overwrite=args.overwrite,
            ffmpeg_bin=ffmpeg_bin,
        )

        if args.verbose and result.ffmpeg_output:
            print(result.ffmpeg_output)

        if result.success:
            successful += 1
            if args.verbose:
                print(f"[{idx}/{total}] DONE")
            else:
                print("DONE")
        else:
            failed += 1
            if args.verbose:
                print(f"[{idx}/{total}] FAILED: {result.error_message}")
            else:
                print("FAILED")
                if result.error_message:
                    print(f"    Error: {result.error_message}", file=sys.stderr)

    elapsed = time.monotonic() - start_time

    print()
    print("------------------------------")
    print("Processing complete!")
    print(f"Successful: {successful}")
    print(f"Failed: {failed}")
    if parse_result.errors:
        print(f"Skipped (invalid): {len(parse_result.errors)}")
    print(f"Total time: {elapsed:.2f}s")
    print(f"Output: {_format_output_dir(output_dir)}")
    print("------------------------------")

    return 0 if failed == 0 else 1


def main() -> None:
    """Entrypoint for the CLI."""
    sys.exit(run_cli())


if __name__ == "__main__":
    main()
