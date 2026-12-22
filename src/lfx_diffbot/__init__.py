"""Diffbot components for Langflow (extension bundle ``diffbot``).

Saved flows reference components as ``ext:diffbot:<Class>@official``.
"""

from importlib.metadata import PackageNotFoundError, version

from lfx_diffbot.components.diffbot import (
    DiffbotDqlQuery,
    DiffbotExtract,
    DiffbotLlmAsk,
    DiffbotNewsSearch,
    DiffbotOrganizationSearch,
    DiffbotPersonSearch,
    DiffbotWebSearch,
)

try:
    __version__ = version("lfx-diffbot")
except PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = [
    "DiffbotDqlQuery",
    "DiffbotExtract",
    "DiffbotLlmAsk",
    "DiffbotNewsSearch",
    "DiffbotOrganizationSearch",
    "DiffbotPersonSearch",
    "DiffbotWebSearch",
    "__version__",
]
