"""Startet BandControl ohne Konsolenfenster (Doppelklick oder Verknüpfung)."""
import os
import sys
from pathlib import Path

# Without a console (pythonw / BandControl.exe) stdout and stderr are None. Some libraries (pywebview's
# local server, pythonnet) write there anyway and then hang or fail, so give them somewhere to write.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bandcontrol.app import main  # noqa: E402

main()
