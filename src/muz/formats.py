"""File extensions muz knows about.

muz handles MP3 and FLAC, and nothing else, on purpose: every action writes
tags, and a half-supported format is a source of silent damage. Other audio
formats are counted and reported so nothing disappears unnoticed, but they are
never opened.
"""

# Files muz is allowed to read and modify.
AUDIO_EXTS = frozenset({".mp3", ".flac"})
WRITABLE_EXTS = AUDIO_EXTS

# Audio muz deliberately does not handle. Counted in the statistics so a stray
# M4A or Opus file is visible; never tagged, never converted.
FOREIGN_AUDIO_EXTS = frozenset(
    {
        ".m4a", ".mp4", ".aac", ".alac", ".ogg", ".oga", ".opus", ".wma", ".wav",
        ".aif", ".aiff", ".ape", ".wv", ".mpc", ".dsf", ".dff",
    }
)

LOSSLESS_EXTS = frozenset({".flac"})

IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
LYRICS_EXTS = frozenset({".lrc", ".txt"})
