"""Browser UI for Ab Initio Migration Studio (stdlib only).

Run it with::

    python -m abinitio_migration_studio.ui

or via the CLI alias::

    python -m abinitio_migration_studio.cli ui

It serves a single-page UI on http://127.0.0.1:8000 by default and
exposes a small JSON API (see :mod:`abinitio_migration_studio.ui.server`).
No extra dependencies are needed beyond the CLI requirements.
"""

from __future__ import annotations

__all__ = ["server"]
