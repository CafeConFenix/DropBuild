"""DropBuild entry point.

Windowed (tkinter) application: running or freezing this file gives you the GUI.
The logic lives in the `dropbuild` package; this thin launcher keeps `python main.py`
and PyInstaller (`pyinstaller --onefile --noconsole main.py`) working out of the box.
"""
from dropbuild.gui import main

if __name__ == "__main__":
    main()
