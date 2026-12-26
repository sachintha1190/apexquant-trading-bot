"""Cross-platform single-command launcher for the ApexQuant Trading Bot."""

from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from threading import Timer

ROOT = Path(__file__).resolve().parent


def ensure_dependencies() -> None:
    required = ["fastapi", "uvicorn", "websockets", "pydantic", "sqlalchemy", "jwt", "bcrypt", "numpy", "pandas", "requests", "yfinance"]
    missing = []
    for mod in required:
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        print(f"Installing missing packages: {', '.join(missing)}...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])


def main() -> None:
    os.chdir(ROOT)
    ensure_dependencies()
    host = os.getenv("BOT_HOST", "0.0.0.0")
    port = int(os.getenv("BOT_PORT", "8000"))
    open_browser = os.getenv("NO_BROWSER", "0") != "1"

    print("=" * 64)
    print("  ApexQuant Multi-Asset Trading Bot (Paper Trading + Backtester)")
    print(f"  Dashboard URL: http://localhost:{port}")
    print("  Press Ctrl+C to stop.")
    print("=" * 64)

    if open_browser:
        Timer(1.6, lambda: webbrowser.open(f"http://localhost:{port}")).start()

    import uvicorn
    uvicorn.run("main:app", host=host, port=port, reload=False, log_level="info")


if __name__ == "__main__":
    main()
