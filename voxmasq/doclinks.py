"""Links into Voxmasq's documentation, which the settings app opens.

Every link is built from `BASE`, the docs folder on GitHub, so a docs site can
replace it in one place. Each anchor is a heading's GitHub anchor, and a test
checks that every link here names a heading that exists.
"""

from .backends import BACKENDS

BASE = "https://github.com/nyrda/voxmasq/blob/main/docs/"

# (page, anchor) of the sections the app links to.
LOCAL_MODELS = ("backends.md", "qwen-local")
PRIVACY = ("backends.md", "privacy")
CORRECTION = ("correction.md", "set-it-up")


def url(page, anchor=None):
    return BASE + page + (f"#{anchor}" if anchor else "")


def backend(name):
    """The section about a backend, which docs/backends.md heads with its name."""
    return ("backends.md", name)


def every():
    """Every (page, anchor) the app links to."""
    return [LOCAL_MODELS, PRIVACY, CORRECTION, *(backend(name) for name in BACKENDS)]
