"""Python port of audioKey() from the «Алданба!» project (src/lib/audio-key.ts).

Aldanba names each mp3 "<lang>-<hash>.mp3", where the hash is computed from "<lang>|<voice>|<text>".
Used only by tools/import_aldanba.py; the Flask app never imports this.
"""

AUDIO_VERSION = ""  # same as AUDIO_VERSION in Aldanba's audio-key.ts


def _imul(a, b):
    """JavaScript Math.imul for non-negative 32-bit values."""
    return (a * b) & 0xFFFFFFFF


def _b36(n):
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    if n == 0:
        return "0"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out


def audio_key(lang, voice, text):
    """Double FNV-style hash over UTF-16 code units (JavaScript charCodeAt)."""
    s = f"{AUDIO_VERSION}{lang}|{voice}|{text.strip()}"
    units = s.encode("utf-16-le")
    h1, h2 = 0x811C9DC5, 0x01000193
    for i in range(0, len(units), 2):
        c = units[i] | (units[i + 1] << 8)
        h1 = _imul(h1 ^ c, 16777619)
        h2 = _imul(h2 ^ c, 2246822519)
    return f"{lang}-{_b36(h1)}{_b36(h2)}"
