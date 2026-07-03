"""Eval Doctor - an eval coverage auditor for RAG and agent systems."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("eval-doctor")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0.dev0"
