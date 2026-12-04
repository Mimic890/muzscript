"""muz - music library maintenance tool."""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _package_version

# One source of truth: the version in pyproject.toml, seen through the installed
# metadata, so the CLI, the User-Agent and the image tag cannot drift apart.
try:
    __version__ = _package_version("muz")
except PackageNotFoundError:  # running straight from a source tree
    __version__ = "0.0.0+src"
