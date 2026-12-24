"""Setup flow: python setup_assistant.py. Standard library until requirements.txt is installed."""

import sys
from pathlib import Path

_OPS = Path(__file__).resolve().parents[1] / "ops"
if str(_OPS) not in sys.path:
    sys.path.insert(0, str(_OPS))
