# FFmpeg Batch Video Clipper

A lightweight command-line utility for batch-extracting segments from a video file using **Python 3.10+** and **FFmpeg stream copying** (`-c copy`), preserving the original video, audio, and auxiliary streams without re-encoding.

## Overview

Given an input video and a text file containing `start - end` timestamp ranges, `clipper.py`:

- Validates that `ffmpeg` and `ffprobe` are installed and the input video is readable.
- Parses and validates all timestamp ranges against the video duration.
- Extracts each valid segment sequentially (`clip_001.ext`, `clip_002.ext`, ...) into an output directory while preserving the original container extension.
- Uses FFmpeg `-map 0 -c copy` exclusively—never re-encoding or applying filters.

## Requirements & Installation (Fedora / Linux)

### 1. Python

Python **3.10 or newer** is required. No third-party Python packages are needed (`requirements.txt` uses standard library modules only).

Check your Python version:

```bash
python3 --version
```

On Fedora, if needed:

```bash
sudo dnf install python3
```

### 2. FFmpeg & FFprobe

Both `ffmpeg` and `ffprobe` must be installed and available in your `PATH`.

#### Fedora (via RPM Fusion)

FFmpeg is provided through RPM Fusion on Fedora:

```bash
sudo dnf install https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm
sudo dnf install ffmpeg
```

Verify the installation:

```bash
ffmpeg -version
ffprobe -version
```

#### Other Linux Distributions

- **Ubuntu / Debian**: `sudo apt update && sudo apt install ffmpeg`
- **Arch Linux**: `sudo pacman -S ffmpeg`

### 3. Clone / Setup

```bash
git clone <repository-url>
cd auto-clipper
```

### 4. Run from Anywhere (Optional)

To run `clipper` from any directory without typing `python3 /path/to/clipper.py`, make `clipper.py` executable and symlink it into `~/.local/bin` (which is included in `PATH` on Fedora and most Linux distributions):

```bash
chmod +x /path/to/auto-clipper/clipper.py
mkdir -p ~/.local/bin
ln -s /path/to/auto-clipper/clipper.py ~/.local/bin/clipper
```

Replace `/path/to/auto-clipper` with your actual repository path (or run `ln -s "$(pwd)/clipper.py" ~/.local/bin/clipper` from inside the repository). You can then invoke `clipper` from any folder:

```bash
clipper input.mp4 timestamps.txt
```

> **Note:** Input files (`input.mp4`, `timestamps.txt`) and the default output directory (`./output`) are resolved relative to your current working directory. If `~/.local/bin` is not in your `PATH`, add `export PATH="$HOME/.local/bin:$PATH"` to `~/.bashrc`.

## Usage Examples

Basic usage (writes clips to `./output/`):

```bash
python3 clipper.py input.mp4 timestamps.txt
```

Specify a custom output directory:

```bash
python3 clipper.py input.mp4 timestamps.txt --output ./my_clips
```

Use a custom filename prefix, overwrite existing files, and view detailed FFmpeg logs:

```bash
python3 clipper.py input.mp4 timestamps.txt --output ./highlights --prefix highlight --overwrite --verbose
```

Display CLI help:

```bash
python3 clipper.py --help
```

## Timestamp File Format

Create a plain text file with one `start - end` range per line. See [`timestamps.example.txt`](timestamps.example.txt).

Supported formats:
- `MM:SS` (e.g. `3:36 - 3:43`)
- `HH:MM:SS` (e.g. `01:02:10 - 01:03:05`)
- Optional fractional seconds (e.g. `03:36.5 - 03:43.5`)
- Empty lines and extra whitespace around timestamps
- Comment lines beginning with `#`

Example:

```text
# Intro and key moments
3:36 - 3:43
9:02 - 9:09
12:15 - 12:28
01:02:10 - 01:03:05
```

Invalid lines (bad syntax, `end <= start`, or timestamps exceeding the video duration) are reported with their line numbers, and valid entries continue processing.

## CLI Options

| Option | Description |
| --- | --- |
| `video` | Path to the input video file (positional) |
| `timestamps` | Path to the timestamp text file (positional) |
| `-o`, `--output` | Output directory for extracted clips (default: `./output`) |
| `--prefix` | Filename prefix for output clips (default: `clip`) |
| `--overwrite` | Allow overwriting existing output files |
| `-v`, `--verbose` | Display detailed FFmpeg output for each clip |
| `-h`, `--help` | Show help message and exit |

## Known Limitations of Stream-Copy Clipping

Because this tool prioritizes speed and 100% lossless quality via `-c copy` without re-encoding:

- **Keyframe-aligned cuts**: Seeking (`-ss`) when stream-copying snaps to nearby keyframes (I-frames). Actual clip start/end points may differ slightly from the exact requested second depending on your source video's GOP / keyframe interval.
- **Container compatibility with `-map 0`**: All streams from the source container are copied (`-map 0`). If a source file contains container-specific data or timecode streams that the target container rejects during remuxing, FFmpeg will report an error rather than falling back to re-encoding.
