"""PyInstaller entry point for the Anime Tracker desktop app.

Kept intentionally tiny: the real launcher lives in ``backend/launcher.py`` and
is bundled as the ``launcher`` module by ``AnimeTracker.spec``.
"""

from __future__ import annotations

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from launcher import main

    sys.exit(main())
