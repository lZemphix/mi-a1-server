import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "snowball"))
sys.path.insert(0, str(ROOT / "device-status"))