"""Online metadata sources."""

from __future__ import annotations

import importlib.util

from muz.providers.base import Found, Provider, Query


def mornye_available() -> bool:
    """True when the optional `mornye` package can be imported."""
    try:
        return importlib.util.find_spec("mornye") is not None
    except (ImportError, ValueError):
        return False


def get_provider(name: str) -> Provider:
    """``auto`` prefers Mornye when it is installed, else the built-in client."""
    if name in ("auto", "mornye"):
        if mornye_available():
            from muz.providers.mornye import MornyeProvider

            return MornyeProvider()
        if name == "mornye":
            raise RuntimeError(
                "Mornye is not installed. Install it with: pip install 'muz[mornye]' "
                "(it is included in the Docker image). Its metadata lookups also need the "
                "utilities.sflx extension, configured through a Mornye registry."
            )
    from muz.providers.builtin import BuiltinProvider

    return BuiltinProvider()


__all__ = ["Found", "Provider", "Query", "get_provider", "mornye_available"]
