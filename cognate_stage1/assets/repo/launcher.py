"""Run the Cognate archive installed in this repository's Git directory."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
result = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=root,
                        capture_output=True, text=True)
if result.returncode:
    raise SystemExit(result.stderr.strip() or "not a Git repository")
archive = Path(result.stdout.strip()) / "cognate/cognate.pyz"
if not archive.exists():
    raise SystemExit(f"Cognate is not initialized: {archive}")
raise SystemExit(subprocess.call([sys.executable, str(archive), *sys.argv[1:]], cwd=root))
