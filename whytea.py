#!/usr/bin/env python3
"""whytea-dielpea: keep a local offline copy of videos from YouTube sources."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from download_schedule import process_group_options, run_scheduled_process, wait_for_download_time

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
SOURCES_PATH = ROOT / "sources.txt"
ARCHIVE_PATH = ROOT / "archive.txt"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        raise SystemExit(f"Missing config.json: {CONFIG_PATH}")
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Invalid config.json: {exc}")
    if not isinstance(data, dict):
        raise SystemExit("config.json must contain a JSON object")
    return data


def load_sources() -> list[str]:
    if not SOURCES_PATH.exists():
        SOURCES_PATH.write_text(
            "# Put one YouTube channel URL per line.\n"
            "# https://www.youtube.com/@Example/videos\n",
            encoding="utf-8",
        )
        return []
    return [
        x.strip()
        for x in SOURCES_PATH.read_text(encoding="utf-8").splitlines()
        if x.strip() and not x.strip().startswith("#")
    ]


def find_ytdlp() -> str:
    exe = shutil.which("yt-dlp")
    if exe:
        return exe
    raise SystemExit(
        "yt-dlp was not found in PATH. Install system yt-dlp and make sure `yt-dlp --version` works."
    )


def validate_extra_args(cfg: dict) -> list[str]:
    extra_args = cfg.get("extra_args", [])
    if not isinstance(extra_args, list) or not all(isinstance(x, str) for x in extra_args):
        raise SystemExit("config.json: extra_args must be a JSON array of strings")
    return extra_args


def build_command(
    ytdlp: str,
    source: str,
    cfg: dict,
    source_type: str = "auto",
    proxy: str | None = None,
    format_override: str | None = None,
    include_thumbnail: bool = False,
) -> list[str]:
    """Build a yt-dlp command while keeping every download in its channel folder."""
    download_dir = ROOT / str(cfg["download_dir"])
    download_dir.mkdir(parents=True, exist_ok=True)

    output = str(
        download_dir
        / "%(uploader)s"
        / "%(upload_date)s - %(title)s [%(id)s].%(ext)s"
    )

    cmd = [
        ytdlp,
        "--ignore-errors",
        "--no-abort-on-error",
        "--retries",
        str(cfg["retries"]),
        "--fragment-retries",
        str(cfg["fragment_retries"]),
        "--continue",
        "--no-overwrites",
        "--download-archive",
        str(ARCHIVE_PATH),

        "--extractor-args",
        "youtube:player_js_variant=tv",
        "youtube:player_client=web_embedded",

        "--format",
        format_override or str(cfg.get("format_selector") or "398+bestaudio/398"),

        "--output",
        output,
        "--windows-filenames",
        "--restrict-filenames",
        "--write-info-json",
        "--no-clean-infojson",
        "--remote-components",
        "ejs:npm",
    ]


    if include_thumbnail:
        cmd += ["--write-thumbnail", "--convert-thumbnails", "jpg"]

    if proxy:
        cmd += ["--proxy", proxy]

    if source_type == "video":
        cmd.append("--no-playlist")
    else:
        cmd.append("--yes-playlist")
        if source_type == "auto":
            cmd += ["--playlist-end", str(cfg["latest_per_source"])]

    browser = str(cfg.get("cookies_from_browser", "")).strip()
    if browser:
        cmd += ["--cookies-from-browser", browser]

    if cfg.get("no_shorts", True):
        cmd += ["--match-filter", "!is_live"]

    cmd += validate_extra_args(cfg)
    cmd.append(source)
    return cmd


def build_thumbnail_command(
    ytdlp: str, source: str, cfg: dict, source_type: str = "auto",
    proxy: str | None = None,
) -> list[str]:
    """Build an independent yt-dlp process that downloads thumbnails only."""
    download_dir = ROOT / str(cfg["download_dir"])
    download_dir.mkdir(parents=True, exist_ok=True)
    output = str(download_dir / "%(uploader)s" / "%(upload_date)s - %(title)s [%(id)s].%(ext)s")
    cmd = [
        ytdlp, "--no-warnings", "--ignore-errors", "--skip-download",
        "--write-thumbnail", "--convert-thumbnails", "jpg",
        "--output", output, "--windows-filenames", "--restrict-filenames",
        "--extractor-args", "youtube:player_js_variant=tv",
        "--remote-components", "ejs:npm",
    ]
    if proxy:
        cmd += ["--proxy", proxy]
    browser = str(cfg.get("cookies_from_browser", "")).strip()
    if browser:
        cmd += ["--cookies-from-browser", browser]
    if cfg.get("no_shorts", True):
        cmd += ["--match-filter", "!is_live"]
    if source_type == "video":
        cmd.append("--no-playlist")
    else:
        cmd.append("--yes-playlist")
        if source_type == "auto":
            cmd += ["--playlist-end", str(cfg["latest_per_source"])]
    cmd += validate_extra_args(cfg)
    cmd.append(source)
    return cmd


def confirm_format_override(format_override: str | None) -> tuple[str | None, bool]:
    """Warn when a bare numeric format ID may download video without audio."""
    if not format_override or not format_override.isdecimal():
        return format_override, False

    format_id = format_override
    audio_selector = f"{format_id}+bestaudio/{format_id}"
    print(
        f"\nWarning: -f {format_id} selects only format {format_id}. "
        "If it is video-only, the download will have no audio."
    )
    print("  1) Continue with this format only (video may be silent)")
    print(f"  2) Add best audio, using: {audio_selector}")
    print("  3) Cancel")
    while True:
        try:
            choice = input("Choose 1, 2, or 3 [default: 3]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled.")
            return None, True

        if choice in {"", "3"}:
            print("Cancelled.")
            return None, True
        if choice == "1":
            return format_id, False
        if choice == "2":
            return audio_selector, False
        print("Please enter 1, 2, or 3.")


def run_source(
    ytdlp: str, source: str, cfg: dict, source_type: str = "auto",
    proxy: str | None = None,
    format_override: str | None = None,
) -> int:
    print(f"\n=== {source} ===")
    cmd = build_command(ytdlp, source, cfg, source_type, proxy, format_override)
    thumb_cmd = build_thumbnail_command(ytdlp, source, cfg, source_type, proxy)

    while True:
        try:
            wait_for_download_time(cfg)
        except KeyboardInterrupt:
            print("\\nStopped by user.")
            return 130
        print("Starting separate thumbnail worker.")
        try:
            thumbnail_process = subprocess.Popen(thumb_cmd, **process_group_options())
        except OSError as exc:
            thumbnail_process = None
            print(f"Could not start thumbnail worker: {exc}")

        print("Running video/audio downloader.")
        try:
            code, paused = run_scheduled_process(
                cmd,
                cfg,
                extra_processes=[thumbnail_process] if thumbnail_process is not None else (),
                on_output=lambda line: print(line, flush=True),
                wait=False,
            )
            if paused:
                print("Download paused at the end of the schedule; it will resume in the next window.")
                continue
            return code
        except KeyboardInterrupt:
            if thumbnail_process is not None and thumbnail_process.poll() is None:
                thumbnail_process.terminate()
            print("\nStopped by user.")
            return 130

def download_explicit(
    ytdlp: str, source: str, cfg: dict, source_type: str,
    proxy: str | None = None, format_override: str | None = None,
) -> int:
    if source_type == "channel":
        print("Downloading the full channel into videos/<channel>/")
    elif source_type == "playlist":
        print("Downloading the full playlist into videos/<channel>/")
    else:
        print("Downloading one video into videos/<channel>/")
    return run_source(ytdlp, source, cfg, source_type, proxy, format_override)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download subscribed channels, full channels, playlists, or individual videos."
    )
    subparsers = parser.add_subparsers(dest="command")

    def add_proxy_argument(target: argparse.ArgumentParser) -> None:
        target.add_argument(
            "--proxy",
            nargs="?",
            const="127.0.0.1:10808",
            default=argparse.SUPPRESS,
            metavar="[HOST:PORT]",
            help="use a SOCKS5 proxy (default when omitted: 127.0.0.1:10808)",
        )

    def add_format_argument(target: argparse.ArgumentParser) -> None:
        target.add_argument(
            "-f", "--format", dest="format_override", default=argparse.SUPPRESS,
            metavar="FORMAT",
            help="force a yt-dlp format selector or format ID (overrides the default)",
        )

    add_proxy_argument(parser)
    add_format_argument(parser)

    sync = subparsers.add_parser(
        "sync",
        help="download the configured subscribed channels (latest_per_source each)",
    )
    sync.add_argument("--watch", action="store_true", help="repeat the subscription sync")
    sync.add_argument("--interval", type=int, default=1800, help="seconds between watch checks")
    add_proxy_argument(sync)
    add_format_argument(sync)

    channel = subparsers.add_parser("channel", help="download a complete YouTube channel")
    channel.add_argument("url", help="YouTube channel URL")
    add_proxy_argument(channel)
    add_format_argument(channel)

    playlist = subparsers.add_parser("playlist", help="download a complete YouTube playlist")
    playlist.add_argument("url", help="YouTube playlist URL")
    add_proxy_argument(playlist)
    add_format_argument(playlist)

    video = subparsers.add_parser("video", help="download one YouTube video")
    video.add_argument("url", help="YouTube video URL")
    video.add_argument(
        "--list-formats", action="store_true",
        help="list available formats for this video without downloading it",
    )
    add_proxy_argument(video)
    add_format_argument(video)

    formats = subparsers.add_parser(
        "formats", help="list available formats for a video without downloading it"
    )
    formats.add_argument("url", help="YouTube video URL")
    add_proxy_argument(formats)

    parser.add_argument("--once", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--watch", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--interval", type=int, default=1800, help=argparse.SUPPRESS)
    parser.add_argument("--check", action="store_true", help="check yt-dlp and configuration")

    args = parser.parse_args()
    cfg = load_config()
    ytdlp = find_ytdlp()
    proxy_arg = getattr(args, "proxy", None)
    proxy = None
    if proxy_arg:
        if "://" in proxy_arg:
            proxy = proxy_arg
        else:
            if proxy_arg.count(":") != 1:
                raise SystemExit("Invalid --proxy value. Use HOST:PORT, e.g. 192.168.1.100:9050")
            host, port = proxy_arg.rsplit(":", 1)
            if not host or not port.isdigit() or not (1 <= int(port) <= 65535):
                raise SystemExit("Invalid --proxy value. Use HOST:PORT with a port from 1 to 65535")
            proxy = f"socks5://{host}:{port}"
        if proxy_arg == "127.0.0.1:10808":
            proxy = "socks5://127.0.0.1:10808"

    if args.check:
        sources = load_sources()
        print(f"yt-dlp: {subprocess.check_output([ytdlp, '--version'], text=True).strip()}")
        print(f"sources: {len(sources)}")
        print(f"archive: {ARCHIVE_PATH}")
        print("video codec: AV1 preferred, normal format fallback")
        return 0

    format_override = getattr(args, "format_override", None)
    format_override, format_cancelled = confirm_format_override(format_override)
    if format_cancelled:
        return 130

    if args.command == "formats" or (args.command == "video" and args.list_formats):
        cmd = [
            ytdlp, "--list-formats",
            "--extractor-args", "youtube:player_client=web_embedded",
            "--remote-components", "ejs:npm",
        ]
        if proxy:
            cmd += ["--proxy", proxy]
        browser = str(cfg.get("cookies_from_browser", "")).strip()
        if browser:
            cmd += ["--cookies-from-browser", browser]
        cmd.append(args.url)
        print(f"Listing formats for: {args.url}")
        return subprocess.call(cmd)

    if args.command in {"channel", "playlist", "video"}:
        return download_explicit(ytdlp, args.url, cfg, args.command, proxy, format_override)

    sources = load_sources()
    watch = getattr(args, "watch", False)
    interval = getattr(args, "interval", 1800)

    if not sources:
        print(f"No sources configured. Add YouTube channel URLs to {SOURCES_PATH}.")
        return 1

    while True:
        print(
            f"\nwhytea-dielpea | {len(sources)} sources | "
            f"latest {cfg['latest_per_source']} each"
        )
        for index, source in enumerate(sources, 1):
            code = run_source(ytdlp, source, cfg, "auto", proxy, format_override)
            if code not in (0, 1):
                print(f"yt-dlp exited with code {code}; continuing.")
            if index != len(sources):
                time.sleep(max(0, int(cfg["sleep_between_sources"])))
        if not watch:
            break
        try:
            print(f"\nNext check in {max(1, interval)} seconds. Press Ctrl+C to stop.")
            time.sleep(max(1, interval))
        except KeyboardInterrupt:
            print("\nStopped.")
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
