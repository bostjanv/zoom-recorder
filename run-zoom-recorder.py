#!/usr/bin/env python3
"""
Record a Zoom webinar unattended, either now (detached from the
terminal) or at a set local time.

Usage:
    ZOOM_URL='https://...zoom.us/w/...?tk=...' ./run-zoom-recorder.py \
        [-d DUR] [-w DUR] [-f] [TIME]

    -d DUR  Maximum recording length after joining (default 3h)
    -w DUR  How long to wait for the host to start (default 1h)
    -f      Run in the foreground instead of detaching
    TIME    Schedule via a systemd user timer, e.g. '2026-12-03 14:55'

The URL comes from the environment so its access token never
lands in this file or in git.
"""

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DURATION_RE = re.compile(
    r"([0-9]+(\.[0-9]+)?|([0-9]+h)?([0-9]+m)?([0-9]+s)?)"
)


def parse_duration(value):
    if not value or not DURATION_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(
            f"invalid duration: {value} (e.g. 90m, 1h30m, 3600)"
        )
    return value


def schedule_recording(when, duration, wait, zoom_url, script):
    # Validate the calendar expression and find its next occurrence.
    result = subprocess.run(
        ["systemd-analyze", "calendar", when],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env={**os.environ, "LC_ALL": "C"},
        check=True,
    )

    next_elapse = None

    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith("Next elapse:"):
            next_elapse = line.split(":", 1)[1].strip()
            break

    if result.returncode or not next_elapse or next_elapse == "never":
        sys.exit(f"not a future date and time: {when}")

    timestamp = subprocess.check_output(
        ["date", "-d", next_elapse, "+%Y%m%d-%H%M"],
        text=True,
        env={**os.environ, "LC_ALL": "C"},
    ).strip()

    unit = f"zoom-rec-{timestamp}"

    # KillMode=mixed sends SIGTERM only to the main process (node).
    # Node can then stop ffmpeg before PulseAudio, avoiding damage
    # to the MKV recording.
    subprocess.run(
        [
            "systemd-run",
            "--user",
            "--quiet",
            "--collect",
            f"--unit={unit}",
            f"--on-calendar={when}",
            "--timer-property=AccuracySec=1s",
            f"--setenv=ZOOM_URL={zoom_url}",
            f"--setenv=PATH={os.environ['PATH']}",
            "-p", "KillMode=mixed",
            "-p", "TimeoutStopSec=120",
            sys.executable,
            str(script),
            "-f",
            "-d", duration,
            "-w", wait,
        ],
        check=True,
    )

    print(
        f"scheduled for {next_elapse} as {unit} "
        f"(record up to {duration}, wait up to {wait} for the host)"
    )
    print("  list:   systemctl --user list-timers 'zoom-rec-*'")
    print(f"  cancel: systemctl --user stop {unit}.timer")
    print(f"  stop a running recording: systemctl --user stop {unit}.service")


def start_recording(duration, wait, zoom_url, foreground):
    recordings = Path.home() / "recordings"
    recordings.mkdir(parents=True, exist_ok=True)

    name = datetime.now().strftime("webinar-%Y-%m-%d_%H%M")

    output_file = recordings / f"{name}.mkv"
    stdout_file = recordings / f"{name}.out"
    log_file = recordings / f"{name}_logs" / "recorder.log"

    command = [
        "node",
        "zoom-record.js",
        "-u", zoom_url,
        "-d", duration,
        "-w", wait,
        "-o", str(output_file),
    ]

    print(f"started; log: {log_file}", flush=True)

    with open(stdout_file, "wb") as output, open(os.devnull, "rb") as devnull:
        if foreground:
            # Replace Python with Node, just like Bash's exec.
            # Node becomes the main process of the systemd service.
            os.dup2(devnull.fileno(), 0)
            os.dup2(output.fileno(), 1)
            os.dup2(output.fileno(), 2)

            os.execvp(command[0], command)

        else:
            # Equivalent to setsid -f: detach from the terminal
            # and run in a new session.
            subprocess.Popen(
                command,
                stdin=devnull,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )


def main():
    parser = argparse.ArgumentParser(
        description="Record a Zoom webinar unattended."
    )

    parser.add_argument(
        "-d",
        type=parse_duration,
        default="3h",
        metavar="DUR",
        help="maximum recording length after joining (default: 3h)",
    )

    parser.add_argument(
        "-w",
        type=parse_duration,
        default="1h",
        metavar="DUR",
        help="how long to wait for the host to start (default: 1h)",
    )

    parser.add_argument(
        "-f",
        action="store_true",
        help="run in the foreground instead of detaching",
    )

    parser.add_argument(
        "time",
        nargs="?",
        metavar="TIME",
        help="schedule recording at a local date and time",
    )

    args = parser.parse_args()

    zoom_url = os.environ.get("ZOOM_URL")
    if not zoom_url:
        sys.exit("set ZOOM_URL to the full Zoom join link")

    script = Path(__file__).resolve()
    os.chdir(script.parent)

    if args.time is not None:
        schedule_recording(
            args.time,
            args.d,
            args.w,
            zoom_url,
            script,
        )
    else:
        start_recording(
            args.d,
            args.w,
            zoom_url,
            args.f,
        )


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
    except OSError as exc:
        sys.exit(str(exc))

