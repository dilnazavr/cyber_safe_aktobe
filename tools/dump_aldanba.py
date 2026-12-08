"""Dry run of the audio import: for every voiced line in game_content.json print whether
«Алданба!» has a matching recording. Copies nothing.

    python tools/dump_aldanba.py PATH_TO_ALDANBA_REPO
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aldanba_lib import audio_key  # noqa: E402
from import_aldanba import CONTENT, jobs  # noqa: E402

import json  # noqa: E402


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    source = Path(argv[1]).resolve() / "public" / "audio"
    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    missing = 0
    for rel, lang, voice, text in jobs(content):
        key = audio_key(lang, voice, text)
        ok = (source / f"{key}.mp3").is_file()
        missing += not ok
        print(f"{'OK ' if ok else '-- '} {rel:32} {key}.mp3  {text[:50]}")
    print(f"missing: {missing}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
