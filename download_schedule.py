#!/usr/bin/env python3
"""Local-time download-window scheduling shared by Whytea download workers."""
from __future__ import annotations

import datetime as dt
import os
import queue
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterable


SCHEDULE_PAUSED = 75


def _parse_time(value: object, key: str) -> dt.time:
    try:
        hour, minute = str(value).split(":", 1)
        parsed = dt.time(int(hour), int(minute))
    except (TypeError, ValueError):
        raise ValueError(f"download schedule {key} must use HH:MM (24-hour time).")
    return parsed


def schedule_enabled(cfg: dict) -> bool:
    return bool(cfg.get("download_schedule_enabled", False))


def is_download_time(cfg: dict, now: dt.datetime | None = None) -> bool:
    if not schedule_enabled(cfg):
        return True
    now = now or dt.datetime.now().astimezone()
    start = _parse_time(cfg.get("download_start", "02:00"), "download_start")
    end = _parse_time(cfg.get("download_end", "07:00"), "download_end")
    if start == end:
        raise ValueError("download schedule start and end times must be different.")
    current = now.timetz().replace(tzinfo=None)
    if start < end:
        return start <= current < end
    return current >= start or current < end


def wait_for_download_time(
    cfg: dict, *, poll_seconds: int = 20, should_stop: Callable[[], bool] | None = None
) -> bool:
    if not schedule_enabled(cfg):
        return not (should_stop and should_stop())
    announced = False
    while not is_download_time(cfg):
        if should_stop and should_stop():
            return False
        if not announced:
            start = str(cfg.get("download_start", "02:00"))
            end = str(cfg.get("download_end", "07:00"))
            now = dt.datetime.now().astimezone()
            print(
                f"Download schedule closed ({now:%H:%M}). "
                f"Waiting for {start}–{end} local time.",
                flush=True,
            )
            announced = True
        time.sleep(max(1, poll_seconds))
    return not (should_stop and should_stop())


def process_group_options() -> dict:
    """Start yt-dlp in an isolated process group so ffmpeg children can be stopped too."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def stop_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            process.terminate()
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait()


def run_scheduled_process(
    command: list[str],
    cfg: dict,
    *,
    extra_processes: Iterable[subprocess.Popen] = (),
    on_output: Callable[[str], None] | None = None,
    on_start: Callable[[subprocess.Popen], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    wait: bool = True,
) -> tuple[int, bool]:
    """Run a process only inside the configured window; terminate at its end.

    Returns (exit_code, paused_by_schedule). yt-dlp can resume partial files
    because Whytea already enables --continue and --download-archive.
    """
    if wait and not wait_for_download_time(cfg, should_stop=should_stop):
        return 130, False

    if should_stop and should_stop():
        return 130, False

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        **process_group_options(),
    )
    if on_start:
        on_start(process)
    monitored = [process, *list(extra_processes)]
    lines: queue.Queue[str | None] = queue.Queue()

    def read_output() -> None:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                lines.put(line.rstrip())
        finally:
            lines.put(None)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    stream_finished = False

    try:
        while True:
            if schedule_enabled(cfg) and not is_download_time(cfg):
                for item in monitored:
                    stop_process_tree(item)
                reader.join(timeout=2)
                if on_output:
                    on_output("[schedule] Window ended; download paused for the next window.")
                return process.returncode if process.returncode is not None else SCHEDULE_PAUSED, True
    
            try:
                line = lines.get(timeout=0.5)
                if line is None:
                    stream_finished = True
                elif on_output and line:
                    on_output(line)
            except queue.Empty:
                pass
    
            all_finished = all(item.poll() is not None for item in monitored)
            if all_finished and stream_finished:
                break
    
    
    except KeyboardInterrupt:
        for item in monitored:
            stop_process_tree(item)
        reader.join(timeout=2)
        raise
    reader.join(timeout=2)
    return process.returncode or 0, False
