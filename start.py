"""One command to run the demo without Docker:  python start.py      (needs Python 3.11+ and Node 20+)"""
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

root = pathlib.Path(__file__).resolve().parent
venv = root / ".venv"
py = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if sys.version_info < (3, 11):
    sys.exit("Python 3.11 or newer is needed.")
if not py.exists():
    print("Setting up Python packages (first run only)...")
    subprocess.check_call([sys.executable, "-m", "venv", str(venv)])
stamp = venv / "installed.txt"
wanted = (root / "backend/requirements.txt").read_text()
if not stamp.exists() or stamp.read_text() != wanted:
    subprocess.check_call([str(py), "-m", "pip", "install", "-q", "-r", str(root / "backend/requirements.txt")])
    stamp.write_text(wanted)
if not (root / "frontend/dist/index.html").exists():
    npm = shutil.which("npm")
    if not npm:
        sys.exit("Node.js is needed to build the web app: https://nodejs.org")
    print("Building the web app (first run only)...")
    subprocess.check_call([npm, "ci"], cwd=root / "frontend")
    subprocess.check_call([npm, "run", "build"], cwd=root / "frontend")
print("\nReachAll is starting on http://localhost:8000  (password: demo)\nPress Ctrl+C to stop.\n")
threading.Thread(target=lambda: (time.sleep(4), webbrowser.open("http://localhost:8000")), daemon=True).start()
try:
    subprocess.call([str(py), "-m", "uvicorn", "app.main:app", "--port", "8000", "--log-level", "warning"], cwd=root / "backend")
except KeyboardInterrupt:
    pass
