import os
import tempfile
from pathlib import Path

os.environ.setdefault("CUT_LIST_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
