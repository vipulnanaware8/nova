"""Double-click launcher (no console window). Used by the Windows auto-start entry."""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from nova.__main__ import main  # noqa: E402

sys.exit(main())
