"""Set up the Hermes personal assistant. Run: python setup_assistant.py [--section NAME] [--dry-run] [--status]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))

from setup.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
