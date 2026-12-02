import ctypes
from ctypes import wintypes
import threading
import time
import uuid
from typing import Callable, Optional

user32 = ctypes.WinDLL("user32", use_last_error=True)
imm32 = ctypes.WinDLL("imm32", use_last_error=True)
ole32 = ctypes.OleDLL("ole32")
oleaut32 = ctypes.OleDLL("oleaut32")

GUI_CARETBLINKING = 0x00000001
ES_READONLY = 0x0800
GWL_STYLE = -16
COINIT_APARTMENTTHREADED = 0x2
CLSCTX_INPROC_SERVER = 0x1


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", RECT),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("data", ctypes.c_ulonglong * 2),
    ]


def _make_guid(s: str) -> GUID:
    return GUID.from_buffer_copy(uuid.UUID(s).bytes_le)


CLSID_CUIAutomation = _make_guid("{ff48dba4-60ef-4201-aa87-54103eef594e}")
IID_IUIAutomation = _make_guid("{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}")

# UIA ControlType IDs
UIA_CONTROLTYPE_COMBOBOX = 50003
UIA_CONTROLTYPE_EDIT = 50004
UIA_CONTROLTYPE_CUSTOM = 50025
UIA_CONTROLTYPE_GROUP = 50026
UIA_CONTROLTYPE_DOCUMENT = 50030
UIA_CONTROLTYPE_PANE = 50033

# UIA Property IDs
UIA_PROP_BOUNDING_RECT = 30001
UIA_PROP_CONTROL_TYPE = 30003
UIA_PROP_HAS_KB_FOCUS = 30008
UIA_PROP_CLASS_NAME = 30012
UIA_PROP_IS_PASSWORD = 30019
UIA_PROP_IS_TEXT_PATTERN = 30040
UIA_PROP_IS_VALUE_PATTERN = 30043
UIA_PROP_IS_VALUE_READONLY = 30046
UIA_PROP_IS_TEXT_EDIT_PATTERN = 30149
UIA_PROP_IS_TEXT_PATTERN2 = 30119

VT_I4 = 3
VT_R8 = 5
VT_BSTR = 8
VT_BOOL = 11
VT_ARRAY = 0x2000

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG

imm32.ImmGetDefaultIMEWnd.argtypes = [wintypes.HWND]
imm32.ImmGetDefaultIMEWnd.restype = wintypes.HWND

oleaut32.VariantClear.argtypes = [ctypes.POINTER(VARIANT)]
oleaut32.VariantClear.restype = ctypes.c_long
oleaut32.SafeArrayAccessData.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
oleaut32.SafeArrayAccessData.restype = ctypes.c_long
oleaut32.SafeArrayUnaccessData.argtypes = [ctypes.c_void_p]
oleaut32.SafeArrayUnaccessData.restype = ctypes.c_long

_COM_RELEASE_FN = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_UIA_GET_FOCUSED_FN = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
_UIA_GET_PROP_FN = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(VARIANT))

NON_EDIT_CLASSES = {
    "progman",
    "workerw",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "button",
    "syslistview32",
    "systreeview32",
    "dv2controlhost",
    "#32768",
}

_UIA_TLS = threading.local()


def _get_class_name(hwnd: int) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(128)
    n = user32.GetClassNameW(hwnd, buf, 128)
    return buf.value[:n] if n > 0 else ""


def _map_rect_to_norm(
    screen_y: float,
    height_px: float,
    display_rect: Optional[tuple[int, int, int, int]],
) -> tuple[float, float]:
    if display_rect:
        _, dy, _, dh = display_rect
    else:
        dy, dh = 0, max(1, int(user32.GetSystemMetrics(1)))
    dh = max(1, int(dh))
    ny = (float(screen_y) - float(dy)) / float(dh)
    nh = float(max(16.0, height_px)) / float(dh)
    ny = max(0.0, min(0.98, ny))
    nh = max(0.02, min(0.5, nh))
    return round(ny, 4), round(nh, 4)


def _get_thread_uia() -> Optional[int]:
    """Zero-dependency ctypes COM IUIAutomation singleton per thread."""
    ptr = getattr(_UIA_TLS, "uia_ptr", None)
    if ptr:
        return ptr
    if getattr(_UIA_TLS, "uia_failed", False):
        return None
    try:
        try:
            ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        except Exception:
            pass
        p = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_CUIAutomation),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_IUIAutomation),
            ctypes.byref(p),
        )
        if hr == 0 and p.value:
            _UIA_TLS.uia_ptr = p.value
            return p.value
        _UIA_TLS.uia_failed = True
        return None
    except Exception:
        _UIA_TLS.uia_failed = True
        return None


def _uia_prop(get_prop_fn, elem_ptr: int, prop_id: int):
    v = VARIANT()
    try:
        hr = get_prop_fn(elem_ptr, prop_id, ctypes.byref(v))
        if hr != 0:
            return None
        vt = v.vt
        if vt == VT_I4:
            return ctypes.c_int32(v.data[0] & 0xFFFFFFFF).value
        if vt == VT_BOOL:
            return ctypes.c_int16(v.data[0] & 0xFFFF).value != 0
        if vt == VT_BSTR and v.data[0]:
            return ctypes.wstring_at(v.data[0])
        if vt == (VT_ARRAY | VT_R8) and v.data[0]:
            psa = ctypes.c_void_p(v.data[0])
            pdata = ctypes.c_void_p()
            if oleaut32.SafeArrayAccessData(psa, ctypes.byref(pdata)) == 0 and pdata.value:
                try:
                    arr = (ctypes.c_double * 4).from_address(pdata.value)
                    return (float(arr[0]), float(arr[1]), float(arr[2]), float(arr[3]))
                finally:
                    oleaut32.SafeArrayUnaccessData(psa)
        return None
    finally:
        try:
            oleaut32.VariantClear(ctypes.byref(v))
        except Exception:
            pass


def _probe_uia_focused(
    display_rect: Optional[tuple[int, int, int, int]],
    recent_click_ibeam: bool = False,
) -> Optional[dict]:
    """Fast zero-dependency UIA focused control probe (Chrome/Edge/Electron/VSCode/T3/WeChat/Win11 Notepad)."""
    uia_ptr = _get_thread_uia()
    if not uia_ptr:
        return None
    elem_ptr = None
    try:
        vt = ctypes.cast(ctypes.c_void_p(uia_ptr), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        get_focused = _UIA_GET_FOCUSED_FN(vt[8])
        elem = ctypes.c_void_p()
        hr = get_focused(uia_ptr, ctypes.byref(elem))
        if hr != 0 or not elem.value:
            return None
        elem_ptr = elem.value
        evt = ctypes.cast(elem, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        get_prop = _UIA_GET_PROP_FN(evt[10])

        ctype = _uia_prop(get_prop, elem_ptr, UIA_PROP_CONTROL_TYPE)
        if ctype is None:
            return None
        ctype = int(ctype)
        is_pwd = bool(_uia_prop(get_prop, elem_ptr, UIA_PROP_IS_PASSWORD))
        ro_val = _uia_prop(get_prop, elem_ptr, UIA_PROP_IS_VALUE_READONLY)
        is_ro = bool(ro_val) if ro_val is not None else False
        is_text = bool(_uia_prop(get_prop, elem_ptr, UIA_PROP_IS_TEXT_PATTERN))
        is_text2 = bool(_uia_prop(get_prop, elem_ptr, UIA_PROP_IS_TEXT_PATTERN2))
        is_text_edit = bool(_uia_prop(get_prop, elem_ptr, UIA_PROP_IS_TEXT_EDIT_PATTERN))
        is_value = bool(_uia_prop(get_prop, elem_ptr, UIA_PROP_IS_VALUE_PATTERN))
        cls_name = str(_uia_prop(get_prop, elem_ptr, UIA_PROP_CLASS_NAME) or "").lower()

        is_editable = False
        if ctype == UIA_CONTROLTYPE_EDIT or is_pwd:
            is_editable = not is_ro
        elif ctype == UIA_CONTROLTYPE_COMBOBOX:
            is_editable = (not is_ro) and is_value
        elif ctype == UIA_CONTROLTYPE_DOCUMENT:
            # Chrome/Electron/VSCode/T3/Win11 Notepad rich/contenteditable documents:
            # ReadOnly=False with ValuePattern or TextEditPattern or explicit text-box class or I-beam tap
            if not is_ro and (is_text_edit or is_value or (is_text2 and recent_click_ibeam) or ("richedit" in cls_name) or ("notepad" in cls_name) or ("edit" in cls_name)):
                is_editable = True
            elif recent_click_ibeam and (is_text or is_text2) and (ro_val is not True):
                is_editable = True
        elif ctype in (UIA_CONTROLTYPE_CUSTOM, UIA_CONTROLTYPE_GROUP, UIA_CONTROLTYPE_PANE):
            # Custom web/Electron/WeChat text inputs often expose TextEditPattern or editable ValuePattern
            if not is_ro and (is_text_edit or (is_value and (is_text or is_text2))):
                is_editable = True

        if not is_editable:
            return {"active": False, "ctype": ctype, "cls": cls_name}

        ny, nh = 0.5, 0.06
        rect = _uia_prop(get_prop, elem_ptr, UIA_PROP_BOUNDING_RECT)
        if rect and rect[3] > 2.0:
            ny, nh = _map_rect_to_norm(rect[1], min(180.0, rect[3]), display_rect)
        return {
            "active": True,
            "ny": ny,
            "nh": nh,
            "reason": f"uia:{ctype}",
            "password": is_pwd,
        }
    except Exception:
        return None
    finally:
        if elem_ptr:
            try:
                evt = ctypes.cast(ctypes.c_void_p(elem_ptr), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                _COM_RELEASE_FN(evt[2])(elem_ptr)
            except Exception:
                pass


def detect_text_input_focus(
    display_rect: Optional[tuple[int, int, int, int]] = None,
    recent_click_ibeam: bool = False,
    recent_click_ny: float = 0.5,
    use_uia: bool = True,
) -> dict:
    """Detect whether the current Windows foreground focus is an editable text input box."""
    fg = user32.GetForegroundWindow()
    if not fg:
        return {"active": False, "ny": 0.5, "nh": 0.05, "reason": "no_fg"}

    fg_cls = _get_class_name(fg).lower()
    if fg_cls in NON_EDIT_CLASSES:
        return {"active": False, "ny": 0.5, "nh": 0.05, "reason": f"non_edit:{fg_cls}"}

    pid = wintypes.DWORD(0)
    tid = user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
    gti = GUITHREADINFO()
    gti.cbSize = ctypes.sizeof(GUITHREADINFO)
    has_gti = bool(tid and user32.GetGUIThreadInfo(tid, ctypes.byref(gti)))

    # 1. Strongest native signal: blinking Win32 caret inside focused window
    if has_gti and gti.hwndCaret:
        rc = gti.rcCaret
        cw = rc.right - rc.left
        ch = rc.bottom - rc.top
        caret_blinking = bool(gti.flags & GUI_CARETBLINKING)
        if caret_blinking or (0 <= cw <= 40 and 6 <= ch <= 220):
            pt = POINT(rc.left, rc.top)
            user32.ClientToScreen(gti.hwndCaret, ctypes.byref(pt))
            ny, nh = _map_rect_to_norm(pt.y, max(20, ch), display_rect)
            return {
                "active": True,
                "ny": ny,
                "nh": nh,
                "reason": "win32_caret",
                "fg": fg_cls,
            }

    # 2. Focused child HWND class check (standard Edit / RichEdit / Scintilla)
    if has_gti and gti.hwndFocus:
        fcls = _get_class_name(gti.hwndFocus).lower()
        if fcls not in NON_EDIT_CLASSES and any(k in fcls for k in ("edit", "richedit", "scintilla", "notepadtextbox")):
            style = user32.GetWindowLongW(gti.hwndFocus, GWL_STYLE)
            if not (fcls == "edit" and (style & ES_READONLY)):
                wr = RECT()
                ny, nh = recent_click_ny, 0.06
                if user32.GetWindowRect(gti.hwndFocus, ctypes.byref(wr)) and wr.bottom > wr.top:
                    ny, nh = _map_rect_to_norm(wr.top, min(140, wr.bottom - wr.top), display_rect)
                return {
                    "active": True,
                    "ny": ny,
                    "nh": nh,
                    "reason": f"win32_class:{fcls}",
                    "fg": fg_cls,
                }

    # 3. Zero-dependency UI Automation check (Chrome / Edge / Electron / VSCode / T3 / Win11 Notepad / WeChat)
    if use_uia:
        uia_res = _probe_uia_focused(display_rect, recent_click_ibeam=recent_click_ibeam)
        if uia_res is not None and uia_res.get("active"):
            return {
                "active": True,
                "ny": uia_res.get("ny", recent_click_ny),
                "nh": uia_res.get("nh", 0.06),
                "reason": uia_res.get("reason", "uia"),
                "fg": fg_cls,
            }

    # 4. I-beam cursor click heuristic (catches custom-rendered / canvas / web inputs on tap)
    if recent_click_ibeam:
        return {
            "active": True,
            "ny": round(max(0.0, min(0.98, float(recent_click_ny))), 4),
            "nh": 0.06,
            "reason": "ibeam_click",
            "fg": fg_cls,
        }

    return {"active": False, "ny": 0.5, "nh": 0.05, "reason": "none", "fg": fg_cls}


class ImeFocusWatcher:
    """Watches PC text-input focus transitions and pushes {"t":"ime", ...} events to remote clients."""

    def __init__(self):
        self._lock = threading.Lock()
        self._running = False
        self._wake = threading.Event()
        self._listeners: list[Callable[[dict], None]] = []
        self._rect_provider: Optional[Callable[[], Optional[tuple[int, int, int, int]]]] = None
        self._cursor_provider: Optional[Callable[[], str]] = None

        self._active = False
        self._ny = 0.5
        self._nh = 0.06
        self._seq = 0
        self._reason = "init"

        # Click-triggered instant check metadata
        self._pending_checks: list[float] = []
        self._last_click_ts = 0.0
        self._last_click_ibeam = False
        self._last_click_ny = 0.5
        self._click_force_reopen = False

    def configure(
        self,
        rect_provider: Callable[[], Optional[tuple[int, int, int, int]]],
        cursor_provider: Callable[[], str],
    ) -> None:
        self._rect_provider = rect_provider
        self._cursor_provider = cursor_provider

    def add_listener(self, fn: Callable[[dict], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
        threading.Thread(target=self._loop, daemon=True, name="NN-ImeWatcher").start()

    def stop(self) -> None:
        with self._lock:
            self._running = False
        self._wake.set()

    def notify_click(self, nx: Optional[float], ny: Optional[float], cursor_shape: Optional[str] = None) -> None:
        """Called whenever a remote client left-clicks inside the desktop."""
        now = time.monotonic()
        cur = cursor_shape
        if not cur and self._cursor_provider:
            try:
                cur = self._cursor_provider()
            except Exception:
                cur = "arrow"
        is_ibeam = (cur == "ibeam")
        with self._lock:
            self._last_click_ts = now
            self._last_click_ibeam = is_ibeam
            if ny is not None:
                try:
                    self._last_click_ny = max(0.0, min(1.0, float(ny)))
                except Exception:
                    pass
            # Always re-open phone IME when user taps an input box (even if already focused on PC)
            self._click_force_reopen = True
            self._pending_checks = [now + 0.06, now + 0.22, now + 0.48]
        self._wake.set()

    def get_state(self) -> dict:
        with self._lock:
            return {
                "t": "ime",
                "open": self._active,
                "ny": self._ny,
                "nh": self._nh,
                "seq": self._seq,
                "reason": self._reason,
            }

    def _emit(self, payload: dict) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(payload)
            except Exception:
                pass

    def _loop(self) -> None:
        while self._running:
            now = time.monotonic()
            wait_s = 0.45
            from_click = False
            has_pending = False
            with self._lock:
                if self._pending_checks:
                    has_pending = True
                    nxt = self._pending_checks[0]
                    if now >= nxt:
                        self._pending_checks.pop(0)
                        from_click = True
                        wait_s = 0.0
                    else:
                        wait_s = max(0.02, min(0.45, nxt - now))
            if wait_s > 0.0:
                woken = self._wake.wait(timeout=wait_s)
                self._wake.clear()
                if not self._running:
                    break
                # If woken early by a new click or waiting on a scheduled click check, re-evaluate timing first
                if woken or has_pending:
                    continue
                # Otherwise periodic timeout elapsed: fall through and run background poll!

            rect = None
            if self._rect_provider:
                try:
                    rect = self._rect_provider()
                except Exception:
                    rect = None

            cur_shape = ""
            if self._cursor_provider:
                try:
                    cur_shape = self._cursor_provider()
                except Exception:
                    cur_shape = ""

            with self._lock:
                click_age = time.monotonic() - self._last_click_ts
                recent_ibeam = (click_age < 1.5) and (self._last_click_ibeam or cur_shape == "ibeam")
                click_ny = self._last_click_ny
                force_reopen = self._click_force_reopen and from_click
                if from_click and not self._pending_checks:
                    self._click_force_reopen = False

            res = detect_text_input_focus(
                display_rect=rect,
                recent_click_ibeam=recent_ibeam,
                recent_click_ny=click_ny,
                use_uia=True,
            )
            new_active = bool(res.get("active"))
            new_ny = float(res.get("ny", click_ny))
            new_nh = float(res.get("nh", 0.06))
            new_reason = str(res.get("reason", ""))

            should_emit = False
            payload = None
            with self._lock:
                changed = (new_active != self._active)
                moved_sig = new_active and (abs(new_ny - self._ny) > 0.08)
                reopen_on_tap = new_active and force_reopen
                if changed or reopen_on_tap or moved_sig:
                    self._active = new_active
                    self._ny = round(new_ny, 4)
                    self._nh = round(new_nh, 4)
                    self._reason = new_reason
                    self._seq += 1
                    should_emit = True
                    payload = {
                        "t": "ime",
                        "open": self._active,
                        "ny": self._ny,
                        "nh": self._nh,
                        "seq": self._seq,
                        "reason": self._reason,
                    }
                    if reopen_on_tap:
                        self._click_force_reopen = False
            if should_emit and payload is not None:
                self._emit(payload)


ime_watcher = ImeFocusWatcher()
