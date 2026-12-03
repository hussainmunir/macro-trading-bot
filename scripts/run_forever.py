"""Process-level watchdog: launches the trading server and keeps it alive forever.

The in-process HealthService restarts crashed/stalled *agents*.  This launcher covers what it cannot:
the whole process dying, or the event loop being frozen so completely that nothing answers.

It restarts the server when
  * the process exits (crash, OOM, ...), or
  * `/api/v1/health/live` fails `--fail-threshold` times in a row (hung / unresponsive), or
  * the scanner heartbeat is older than `--autonomous-stall` seconds even after in-process healing.

It never gives up (exponential backoff capped at 60 s, reset after a healthy stretch) and never
changes trading state: the kill switch is persisted by the server, positions/ledger are on disk.

Run:  .venv/Scripts/python.exe scripts/run_forever.py            (Ctrl+C stops server and watchdog)
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "data" / "watchdog.log"
EVENTS = ROOT / "data" / "health_events.jsonl"


def log(msg: str) -> None:
    line = f"{datetime.now(UTC).isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def record_event(kind: str, detail: str) -> None:
    try:
        with EVENTS.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"time": datetime.now(UTC).isoformat(), "kind": kind, "component": "process",
                                 "detail": detail, "severity": "critical"}) + "\n")
    except OSError:
        pass


def probe(base: str, timeout: float = 5.0) -> dict | None:
    try:
        with urllib.request.urlopen(f"{base}/api/v1/health/live", timeout=timeout) as r:
            return json.loads(r.read().decode())
    except (urllib.error.URLError, OSError, ValueError):
        return None


NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


LOG_MAX_BYTES = 50 * 1024 * 1024   # server.*.log rotate at 50 MB
LOG_BACKUPS = 3                     # keep .1 .. .3 (max ~200 MB per stream)


def rotate_file(path: Path) -> None:
    for i in range(LOG_BACKUPS, 0, -1):
        src = path.with_name(f"{path.name}.{i - 1}") if i > 1 else path
        dst = path.with_name(f"{path.name}.{i}")
        if src.exists():
            try:
                dst.unlink(missing_ok=True)
                src.rename(dst)
            except OSError:
                pass


def pump(stream, path: Path) -> None:
    """Copy a child pipe into a size-rotated log file (the watchdog owns the file, so rotation works on Windows)."""
    fh = path.open("ab")
    try:
        for line in iter(stream.readline, b""):
            fh.write(line)
            fh.flush()
            if fh.tell() >= LOG_MAX_BYTES:
                fh.close()
                rotate_file(path)
                fh = path.open("ab")
    except (OSError, ValueError):
        pass
    finally:
        fh.close()


def start_server(host: str, port: int) -> subprocess.Popen:
    import threading

    for name in ("server.stdout.log", "server.stderr.log"):
        p = ROOT / name
        if p.exists() and p.stat().st_size >= LOG_MAX_BYTES:
            rotate_file(p)
    exe = sys.executable
    if sys.platform == "win32" and exe.lower().endswith("pythonw.exe"):
        exe = exe[: -len("pythonw.exe")] + "python.exe"  # the watchdog may run windowless (logon task)
    cmd = [exe, "-m", "uvicorn", "trading_platform.api.server:app", "--host", host, "--port", str(port),
           "--log-level", "info", "--no-access-log"]
    log(f"starting server: {' '.join(cmd)}")
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOWIN)
    threading.Thread(target=pump, args=(proc.stdout, ROOT / "server.stdout.log"), daemon=True).start()
    threading.Thread(target=pump, args=(proc.stderr, ROOT / "server.stderr.log"), daemon=True).start()
    return proc


def kill_tree(pid: int) -> None:
    """Kill a process and its children (the venv python.exe launcher spawns the real server as a child)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)
    else:
        try:
            import os
            import signal

            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def listeners_on(port: int) -> list[int]:
    """PIDs listening on 127.0.0.1:<port> (parsed from netstat, no extra dependency)."""
    pids: set[int] = set()
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=15, creationflags=NOWIN).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].endswith(f":{port}"):
            try:
                pids.add(int(parts[4]))
            except ValueError:
                pass
    return sorted(pids)


def free_port(base: str, port: int) -> None:
    """Clear an orphaned copy of OUR server from the port; never touch an unrelated program."""
    pids = listeners_on(port)
    if not pids:
        return
    if probe(base, 3.0) is None:
        log(f"port {port} is held by pid(s) {pids} that do not answer as the trading server; leaving them alone")
        return
    log(f"killing orphaned trading server on port {port}: pid(s) {pids}")
    for pid in pids:
        kill_tree(pid)
    time.sleep(2)


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            log("server ignored terminate; killing")
    kill_tree(proc.pid)  # also reaps the real server if only the launcher exited


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--poll", type=float, default=10.0, help="seconds between health probes")
    ap.add_argument("--startup-grace", type=float, default=90.0, help="seconds allowed for first successful probe")
    ap.add_argument("--fail-threshold", type=int, default=4, help="consecutive failed probes before restart")
    ap.add_argument("--autonomous-stall", type=float, default=600.0, help="scanner heartbeat age that forces a restart")
    ap.add_argument("--lock-port", type=int, default=8765, help="local port held open as a single-instance lock")
    args = ap.parse_args()
    base = f"http://{args.host}:{args.port}"

    # Single-instance lock: a second watchdog (e.g. the logon task firing while one already runs) exits at once.
    import socket

    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(("127.0.0.1", args.lock_port))
        lock.listen(1)
    except OSError:
        log(f"another watchdog already holds lock port {args.lock_port}; exiting")
        return 3

    if probe(base, 3.0) is not None:
        log(f"a server is already answering on {base}; stop it first (this launcher must own the process).")
        return 2

    restarts, backoff = 0, 2.0
    try:
        while True:
            free_port(base, args.port)
            proc = start_server(args.host, args.port)
            started = time.monotonic()
            healthy_since: float | None = None
            fails = 0
            reason = ""
            while True:
                time.sleep(args.poll)
                if proc.poll() is not None:
                    reason = f"process exited with code {proc.returncode}"
                    break
                st = probe(base)
                now = time.monotonic()
                if st is None:
                    if now - started > args.startup_grace:
                        fails += 1
                        if fails >= args.fail_threshold:
                            reason = f"health probe failed {fails}x in a row (server unresponsive)"
                            break
                    continue
                fails = 0
                healthy_since = healthy_since or now
                age = st.get("autonomous_age_s")
                if age is not None and age > args.autonomous_stall and now - started > args.startup_grace:
                    reason = f"scanner heartbeat {age:.0f}s old (in-process healing did not recover it)"
                    break
                if now - healthy_since > 300 and restarts:
                    restarts, backoff = 0, 2.0  # a healthy stretch resets the backoff
            restarts += 1
            log(f"RESTARTING (#{restarts}): {reason}")
            record_event("process_restart", reason)
            stop_server(proc)
            free_port(base, args.port)
            log(f"waiting {backoff:.0f}s before restart")
            time.sleep(backoff)
            backoff = min(backoff * 2, 60.0)
    except KeyboardInterrupt:
        log("watchdog interrupted; stopping server")
        try:
            stop_server(proc)
        except Exception:  # noqa: BLE001
            pass
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
