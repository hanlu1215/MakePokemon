"""Local launcher used by start.bat.

* Always binds to 127.0.0.1 (loopback only).
* Waits for /api/health in a helper thread and opens the default browser.
* Writes data/app.pid so stop.bat can find the exact process.
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

from .config import Settings
from .db import Database

LOOPBACK_HOST = "127.0.0.1"


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def _wait_and_open(url: str, health_url: str, timeout: float = 40.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.5) as response:
                if response.status == 200:
                    break
        except (urllib.error.URLError, OSError, TimeoutError):
            time.sleep(0.35)
    else:
        print(f"[WARN] Server did not become ready in {int(timeout)}s. Open {url} manually.")
        return
    try:
        webbrowser.open(url)
    except Exception as exc:  # pragma: no cover - depends on desktop environment
        print(f"[WARN] Could not open the default browser automatically ({exc}). Open {url} manually.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start Pokémon TCG Print Studio on 127.0.0.1")
    parser.add_argument("--port", type=int, default=None, help="Port to listen on (default: .env POKEPRINT_PORT or 8000)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically")
    parser.add_argument("--reload", action="store_true", help="Development only: enable uvicorn auto-reload")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    port = args.port or settings.port or 8000
    if not (1 <= port <= 65535):
        print(f"[ERROR] Invalid port: {port}")
        return 2

    try:
        settings.ensure_dirs()
        db = Database(settings.db_url)
        db.init_db()
        db.dispose()
    except Exception as exc:
        print(f"[ERROR] Could not initialise local data/SQLite: {exc}")
        print("        Check that the project folder is writable and try again.")
        return 1

    if _port_in_use(LOOPBACK_HOST, port):
        print(f"[ERROR] Port {port} on {LOOPBACK_HOST} is already in use.")
        print("        * If the app is already running, just open the URL in your browser.")
        print("        * Run stop.bat to stop a previous instance, or set POKEPRINT_PORT in .env.")
        return 1

    pid_path = settings.data_dir / "app.pid"
    url = f"http://{LOOPBACK_HOST}:{port}"
    health_url = f"{url}/api/health"
    try:
        pid_path.write_text(str(os.getpid()), encoding="utf-8")
    except OSError as exc:
        print(f"[WARN] Could not write PID file: {exc}")

    print("=" * 64)
    print("  Pokemon TCG Print Studio")
    print(f"  URL:   {url}")
    print(f"  Data:  {settings.data_dir}")
    print(f"  PDFs:  {settings.pdf_dir}")
    print("  Press Ctrl+C in this window (or run stop.bat) to stop the server.")
    print("=" * 64)

    if not args.no_browser:
        threading.Thread(
            target=_wait_and_open, args=(url, health_url), daemon=True
        ).start()

    try:
        import uvicorn

        uvicorn.run(
            "app.main:app",
            host=LOOPBACK_HOST,
            port=port,
            log_level="info",
            access_log=False,
            reload=args.reload,
            reload_dirs=["app"] if args.reload else None,
        )
    except KeyboardInterrupt:
        print("\n[INFO] Server stopped.")
    except OSError as exc:
        print(f"[ERROR] Failed to start the local server: {exc}")
        if "10048" in str(exc) or "address" in str(exc).lower():
            print("        The port may be in use. Run stop.bat or choose another port in .env.")
        return 1
    except Exception as exc:  # pragma: no cover - defensive
        print(f"[ERROR] Unexpected server error: {type(exc).__name__}: {exc}")
        return 1
    finally:
        try:
            if pid_path.exists() and pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_path.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
