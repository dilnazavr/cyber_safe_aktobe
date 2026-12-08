"""Copy ready-made narration from the «Алданба!» project into static/audio with scene-based names.

Aldanba names every mp3 by a hash of (language, voice, text). Our scene texts are taken word-for-word
from Aldanba lessons, so the same hash finds the right recording:

    static/audio/m1_s03_ru.mp3          <- scene narration
    static/audio/m1_s04_explain_kk.mp3  <- explanation after an interactive choice

Usage:
    python tools/import_aldanba.py PATH_TO_ALDANBA_REPO [--strict]

--strict  exit with code 1 if any file is missing (used by tools/make_release.py).
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aldanba_lib import audio_key  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
CONTENT = PROJECT / "game_content.json"
STATIC = PROJECT / "static"


def jobs(content):
    """Yield (target_rel_path, lang, voice, text) for every voiced line in game_content.json."""
    for module in content["modules"]:
        for scene in module["scenes"]:
            for lang in content["languages"]:
                yield scene["audio"][lang], lang, scene.get("voice", "n"), scene["text"][lang]
            inter = scene.get("interaction") or {}
            if inter.get("explanation_audio"):
                for lang in content["languages"]:
                    yield inter["explanation_audio"][lang], lang, "n", inter["explanation"][lang]


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    source = Path(argv[1]).resolve() / "public" / "audio"
    strict = "--strict" in argv
    if not source.is_dir():
        print(f"Aldanba audio folder not found: {source}")
        return 2
    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    copied, missing, manifest = 0, [], {}
    for rel, lang, voice, text in jobs(content):
        key = audio_key(lang, voice, text)
        src = source / f"{key}.mp3"
        dst = STATIC / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_file():
            shutil.copyfile(src, dst)
            copied += 1
            manifest[rel] = {"source": f"aldanba/public/audio/{key}.mp3", "lang": lang, "voice": voice, "text": text}
        else:
            missing.append((rel, key, text))
    (STATIC / "audio" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    (STATIC / "audio" / "README.txt").write_text(
        "Озвучка взята из открытого проекта «Алданба!» (github.com/zxcllxc/aldanba), голоса edge-tts.\n"
        "Файлы скопированы tools/import_aldanba.py и переименованы по ID сцен. manifest.json — откуда взят каждый файл.\n",
        encoding="utf-8")
    print(f"copied: {copied}, missing: {len(missing)}")
    for rel, key, text in missing:
        print(f"  MISSING {rel}  ({key}.mp3)  {text[:70]}")
    return 1 if (strict and missing) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
