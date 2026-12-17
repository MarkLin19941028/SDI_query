import ctypes
import sys
import tkinter as tk
from ui_app import SDIQueryApp


def enable_windows_dpi_awareness():
    """Prevent blurry Tkinter text on high-DPI Windows displays."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def main():
    enable_windows_dpi_awareness()
    root = tk.Tk()
    SDIQueryApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()