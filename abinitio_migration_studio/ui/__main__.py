"""Entry point: ``python -m abinitio_migration_studio.ui``."""

from __future__ import annotations

from .server import main

if __name__ == "__main__":
    raise SystemExit(main())
