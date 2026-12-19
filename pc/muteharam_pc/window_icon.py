"""A sharp taskbar icon for an app that runs in a browser window (Edge / Chrome --app).

Such a window takes its taskbar icon from the page's tiny tab icon, stretched. While the app's own background process runs, this finds
its window(s) by title and gives Windows the real .ico: the taskbar's "relaunch icon" property (what the taskbar draws, and what a pin
uses) and the window's own big/small icons (Alt+Tab). Does nothing outside Windows; never raises into the app."""
import ctypes
import re
import sys
import threading
import time
from ctypes import wintypes as W

BROWSER_TAB = re.compile(r"(Microsoft.? Edge|Google Chrome)$")      # an ordinary browser window holding the page as a tab: leave it


class GUID(ctypes.Structure):
    _fields_ = [("a", W.DWORD), ("b", W.WORD), ("c", W.WORD), ("d", ctypes.c_ubyte * 8)]


class KEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", W.DWORD)]


class VARIANT(ctypes.Structure):                                      # PROPVARIANT holding a string
    _fields_ = [("vt", W.WORD), ("r1", W.WORD), ("r2", W.WORD), ("r3", W.WORD), ("text", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


def _guid(a, b, c, *d):
    return GUID(a, b, c, (ctypes.c_ubyte * 8)(*d))


APPMODEL = _guid(0x9F4C2855, 0x9F79, 0x4B39, 0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3)
IPROPERTYSTORE = _guid(0x886D8EEB, 0x8CF2, 0x4446, 0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99)


def _set_properties(hwnd, values):
    """values: {pid: string} on the window's property store. True when committed."""
    get = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    get.argtypes, get.restype = [W.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)], ctypes.c_long
    store = ctypes.c_void_p()
    if get(hwnd, ctypes.byref(IPROPERTYSTORE), ctypes.byref(store)) != 0:
        return False
    table = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    method = lambda i, *types: ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[i])
    set_value = method(6, ctypes.POINTER(KEY), ctypes.POINTER(VARIANT))
    ok = all(set_value(store, ctypes.byref(KEY(APPMODEL, pid)), ctypes.byref(VARIANT(31, 0, 0, 0, text, None))) == 0
             for pid, text in values.items())
    ok = method(7)(store) == 0 and ok                                  # Commit
    method(2)(store)                                                   # Release
    return ok


def _windows(title):
    u = ctypes.windll.user32
    found = []

    def one(hwnd, _):
        if u.IsWindowVisible(hwnd):
            cls, text = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(512)
            u.GetClassNameW(hwnd, cls, 64)
            u.GetWindowTextW(hwnd, text, 512)
            if cls.value.startswith("Chrome_WidgetWin") and title.search(text.value) and not BROWSER_TAB.search(text.value):
                found.append(hwnd)
        return True

    u.EnumWindows(ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)(one), 0)
    return found


def brand_once(title, ico, app_id, name, relaunch, done, icons):
    u = ctypes.windll.user32
    u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, ctypes.c_size_t, ctypes.c_void_p, W.UINT, W.UINT, ctypes.POINTER(ctypes.c_size_t)]
    for hwnd in _windows(title):
        if hwnd not in done:
            # the relaunch values first, the app id last: the taskbar reads them when the id arrives
            if _set_properties(hwnd, {2: relaunch, 3: f"{ico},0", 4: name}) and _set_properties(hwnd, {5: app_id}):
                done.add(hwnd)
        for which, icon in ((1, icons[0]), (0, icons[1])):              # WM_SETICON big, small (the browser may set its own again)
            now = ctypes.c_size_t()
            u.SendMessageTimeoutW(hwnd, 0x007F, which, None, 2, 500, ctypes.byref(now))
            if now.value != icon:
                u.SendMessageTimeoutW(hwnd, 0x0080, which, icon, 2, 500, ctypes.byref(now))


def load_icons(ico):
    load = ctypes.windll.user32.LoadImageW
    load.argtypes, load.restype = [W.HINSTANCE, W.LPCWSTR, W.UINT, ctypes.c_int, ctypes.c_int, W.UINT], ctypes.c_void_p
    return [load(None, str(ico), 1, size, size, 0x10) or 0 for size in (64, 32)]       # IMAGE_ICON, from the file


def keep(title, ico, app_id, name, relaunch, every=2.0):
    """Start the watcher thread. title: a regular expression for the window's title."""
    if sys.platform != "win32":
        return

    def run():
        try:
            icons, done, rx = load_icons(ico), set(), re.compile(title)
            while True:
                brand_once(rx, str(ico), app_id, name, relaunch, done, icons)
                time.sleep(every)
        except Exception as e:                                          # noqa: BLE001 - an icon is never worth an app error
            print(f"window icon: {e}")

    threading.Thread(target=run, daemon=True).start()
