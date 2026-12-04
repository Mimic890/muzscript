"""Online metadata sources."""

from __future__ import annotations

from muz.providers.base import Found, Provider, Query


def get_provider(name: str, acoustid_key: str = "") -> Provider:
    """``auto`` uses MusicBrainz, with the built-in client as a second source."""
    if name in ("auto", "musicbrainz"):
        from muz.providers.musicbrainz import MusicBrainzProvider

        return MusicBrainzProvider(acoustid_key)
    from muz.providers.builtin import BuiltinProvider

    return BuiltinProvider()


__all__ = ["Found", "Provider", "Query", "get_provider"]
