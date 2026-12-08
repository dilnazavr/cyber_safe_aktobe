"""One command for a release: import audio -> run tests -> build ZIP.

    python tools/make_release.py ..\\aldanba-master\\aldanba-master

Result: ../cyber_safe_aktobe.zip next to the project folder.
"""
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

# CYBER_SAFE_AKTOBE/ = the previous version of the project kept next to the new one; not part of the release.
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".venv", "venv", "instance", ".git", ".idea", ".vscode", "CYBER_SAFE_AKTOBE"}
SKIP_FILES = {"aldanba_index.txt", ".env"}


def build_zip(target):
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(PROJECT.rglob("*")):
            rel = path.relative_to(PROJECT)
            if any(part in SKIP_DIRS for part in rel.parts) or path.name in SKIP_FILES or path.suffix == ".pyc":
                continue
            if path.is_file():
                zf.write(path, Path(PROJECT.name) / rel)
                count += 1
    return count


def main(argv):
    if len(argv) > 1:
        import import_aldanba
        print("== 1/3 import audio from Aldanba")
        code = import_aldanba.main([argv[0], argv[1]])
        if code == 2:
            return code
    else:
        print("== 1/3 audio import skipped (no Aldanba path given)")

    print("== 2/3 tests")
    tests = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=PROJECT)
    if tests.returncode != 0:
        print("Tests failed: ZIP was not built.")
        return tests.returncode

    print("== 3/3 zip")
    target = PROJECT.parent / "cyber_safe_aktobe.zip"
    n = build_zip(target)
    print(f"{target} ({n} files, {target.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
