"""Pure-Python keycode mapping shared across Windows, Linux, and headless tests.

Keycode convention (see docs/architecture.md):
  - int (or numeric string) -> Android KeyEvent keycode mapped via ANDROID_KEYCODE_TO_VK
  - "0x.." hex string       -> Windows Virtual-Key (VK) code
  - key name string         -> case-insensitive lookup in VK_MAP (optional "VK_" prefix)
  - single character string -> ASCII uppercase ord(ch)

This module intentionally has zero OS / Win32 / X11 dependencies so it can be
imported safely on any platform and inside unit tests.
"""
from __future__ import annotations

from typing import Optional

VK_MAP: dict[str, int] = {
    "BACKSPACE": 0x08, "BACK": 0x08,
    "TAB": 0x09,
    "ENTER": 0x0D, "RETURN": 0x0D,
    "SHIFT": 0x10, "LSHIFT": 0xA0, "RSHIFT": 0xA1,
    "CTRL": 0x11, "CONTROL": 0x11, "LCTRL": 0xA2, "RCTRL": 0xA3,
    "ALT": 0x12, "MENU": 0x12, "LALT": 0xA4, "RALT": 0xA5,
    "PAUSE": 0x13, "CAPSLOCK": 0x14, "CAPS": 0x14,
    "ESC": 0x1B, "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "PAGEUP": 0x21, "PGUP": 0x21, "PAGEDOWN": 0x22, "PGDN": 0x22,
    "END": 0x23, "HOME": 0x24,
    "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "PRINTSCREEN": 0x2C, "PRTSC": 0x2C,
    "INSERT": 0x2D, "INS": 0x2D, "DELETE": 0x2E, "DEL": 0x2E,
    "WIN": 0x5B, "LWIN": 0x5B, "META": 0x5B, "SUPER": 0x5B, "LSUPER": 0x5B, "CMD": 0x5B,
    "RWIN": 0x5C, "RSUPER": 0x5C, "APPS": 0x5D,
    "VOL_MUTE": 0xAD, "MUTE": 0xAD,
    "VOL_DOWN": 0xAE, "VOLUME_DOWN": 0xAE,
    "VOL_UP": 0xAF, "VOLUME_UP": 0xAF,
    "NUMLOCK": 0x90, "NUM_LOCK": 0x90,
    "SCROLLLOCK": 0x91, "SCROLL_LOCK": 0x91,
    "SNAPSHOT": 0x2C, "SYSRQ": 0x2C, "BREAK": 0x13,
    "MEDIA_NEXT": 0xB0, "MEDIA_PREV": 0xB1, "MEDIA_PLAY": 0xB3,
    "MULTIPLY": 0x6A, "ADD": 0x6B, "SEPARATOR": 0x6C,
    "SUBTRACT": 0x6D, "DECIMAL": 0x6E, "DIVIDE": 0x6F,
    "SEMICOLON": 0xBA, "OEM_1": 0xBA,
    "EQUALS": 0xBB, "EQUAL": 0xBB, "OEM_PLUS": 0xBB,
    "COMMA": 0xBC, "OEM_COMMA": 0xBC,
    "MINUS": 0xBD, "OEM_MINUS": 0xBD,
    "PERIOD": 0xBE, "OEM_PERIOD": 0xBE,
    "SLASH": 0xBF, "OEM_2": 0xBF,
    "GRAVE": 0xC0, "BACKQUOTE": 0xC0, "OEM_3": 0xC0,
    "LBRACKET": 0xDB, "OEM_4": 0xDB,
    "BACKSLASH": 0xDC, "OEM_5": 0xDC,
    "RBRACKET": 0xDD, "OEM_6": 0xDD,
    "QUOTE": 0xDE, "APOSTROPHE": 0xDE, "OEM_7": 0xDE,
}
for _i in range(1, 25):
    VK_MAP[f"F{_i}"] = 0x6F + _i
for _i in range(10):
    VK_MAP[f"NUMPAD{_i}"] = 0x60 + _i
for _c in "0123456789":
    VK_MAP[_c] = ord(_c)
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK_MAP[_c] = ord(_c)

EXTENDED_VKS: set[int] = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5,
}

ANDROID_KEYCODE_TO_VK: dict[int, int] = {
    4: 0x1B,    # BACK -> ESC
    7: 0x30, 8: 0x31, 9: 0x32, 10: 0x33, 11: 0x34,
    12: 0x35, 13: 0x36, 14: 0x37, 15: 0x38, 16: 0x39,
    19: 0x26, 20: 0x28, 21: 0x25, 22: 0x27,  # DPAD
    24: 0xAF, 25: 0xAE,
    61: 0x09, 62: 0x20, 66: 0x0D, 67: 0x08,
    68: 0xC0, 69: 0xBD, 70: 0xBB, 71: 0xDB, 72: 0xDD,
    73: 0xDC, 74: 0xBA, 75: 0xDE, 76: 0xBF, 55: 0xBC, 56: 0xBE,
    111: 0x1B, 112: 0x2E,
    113: 0x11, 114: 0xA3,
    115: 0x14, 117: 0x5B, 118: 0x5C,
    122: 0x24, 123: 0x23, 92: 0x21, 93: 0x22, 124: 0x2D,
}
for _idx in range(29, 55):  # KEYCODE_A(29)..KEYCODE_Z(54)
    ANDROID_KEYCODE_TO_VK[_idx] = ord("A") + (_idx - 29)
for _idx in range(131, 143):  # KEYCODE_F1(131)..KEYCODE_F12(142)
    ANDROID_KEYCODE_TO_VK[_idx] = 0x70 + (_idx - 131)

# 完整电脑键盘（符号/Fn/小键盘）用到的 Android KeyEvent 常量。
ANDROID_KEYCODE_TO_VK.update({
    57: 0x12,   # KEYCODE_ALT_LEFT -> VK_MENU
    58: 0x12,   # KEYCODE_ALT_RIGHT
    59: 0x10,   # KEYCODE_SHIFT_LEFT -> VK_SHIFT
    60: 0x10,   # KEYCODE_SHIFT_RIGHT
    82: 0x5D,   # KEYCODE_MENU -> VK_APPS
    116: 0x91,  # KEYCODE_SCROLL_LOCK
    120: 0x2C,  # KEYCODE_SYSRQ -> VK_SNAPSHOT
    121: 0x13,  # KEYCODE_BREAK -> VK_PAUSE
    143: 0x90,  # KEYCODE_NUM_LOCK
    144: 0x60, 145: 0x61, 146: 0x62, 147: 0x63, 148: 0x64,
    149: 0x65, 150: 0x66, 151: 0x67, 152: 0x68, 153: 0x69,
    154: 0x6F,  # NUMPAD_DIVIDE
    155: 0x6A,  # NUMPAD_MULTIPLY
    156: 0x6D,  # NUMPAD_SUBTRACT
    157: 0x6B,  # NUMPAD_ADD
    158: 0x6E,  # NUMPAD_DOT
    159: 0x6C,  # NUMPAD_COMMA -> VK_SEPARATOR
    160: 0x0D,  # NUMPAD_ENTER
    161: 0x92,  # NUMPAD_EQUALS -> VK_OEM_NEC_EQUAL
})

SHORTCUTS: dict[str, list[str]] = {
    "copy": ["CTRL", "C"],
    "paste": ["CTRL", "V"],
    "cut": ["CTRL", "X"],
    "undo": ["CTRL", "Z"],
    "redo": ["CTRL", "Y"],
    "select_all": ["CTRL", "A"],
    "save": ["CTRL", "S"],
    "find": ["CTRL", "F"],
    "alt_tab": ["ALT", "TAB"],
    "win_d": ["WIN", "D"],
    "show_desktop": ["WIN", "D"],
    "show_windows": ["WIN", "TAB"],
    "screenshot": ["WIN", "SHIFT", "S"],
    "task_manager": ["CTRL", "SHIFT", "ESC"],
    "close_window": ["ALT", "F4"],
    "switch_ime": ["CTRL", "SPACE"],
    "win_space": ["WIN", "SPACE"],
    "vol_up": ["VOL_UP"],
    "vol_down": ["VOL_DOWN"],
    "vol_mute": ["VOL_MUTE"],
}

# Windows VK -> X11 KeySym (<X11/keysymdef.h> & <X11/XF86keysym.h>)
VK_TO_X11_KEYSYM: dict[int, int] = {
    0x08: 0xFF08,  # XK_BackSpace
    0x09: 0xFF09,  # XK_Tab
    0x0D: 0xFF0D,  # XK_Return
    0x10: 0xFFE1,  # XK_Shift_L
    0x11: 0xFFE3,  # XK_Control_L
    0x12: 0xFFE9,  # XK_Alt_L
    0x13: 0xFF13,  # XK_Pause
    0x14: 0xFFE5,  # XK_Caps_Lock
    0x1B: 0xFF1B,  # XK_Escape
    0x20: 0x0020,  # XK_space
    0x21: 0xFF55,  # XK_Page_Up
    0x22: 0xFF56,  # XK_Page_Down
    0x23: 0xFF57,  # XK_End
    0x24: 0xFF50,  # XK_Home
    0x25: 0xFF51,  # XK_Left
    0x26: 0xFF52,  # XK_Up
    0x27: 0xFF53,  # XK_Right
    0x28: 0xFF54,  # XK_Down
    0x2C: 0xFF61,  # XK_Print
    0x2D: 0xFF63,  # XK_Insert
    0x2E: 0xFFFF,  # XK_Delete
    0x5B: 0xFFEB,  # XK_Super_L
    0x5C: 0xFFEC,  # XK_Super_R
    0x5D: 0xFF67,  # XK_Menu
    0x6A: 0xFFAA,  # XK_KP_Multiply
    0x6B: 0xFFAB,  # XK_KP_Add
    0x6C: 0xFFAC,  # XK_KP_Separator
    0x6D: 0xFFAD,  # XK_KP_Subtract
    0x6E: 0xFFAE,  # XK_KP_Decimal
    0x6F: 0xFFAF,  # XK_KP_Divide
    0x90: 0xFF7F,  # XK_Num_Lock
    0x91: 0xFF14,  # XK_Scroll_Lock
    0x92: 0xFFBD,  # XK_KP_Equal
    0xA0: 0xFFE1,  # XK_Shift_L
    0xA1: 0xFFE2,  # XK_Shift_R
    0xA2: 0xFFE3,  # XK_Control_L
    0xA3: 0xFFE4,  # XK_Control_R
    0xA4: 0xFFE9,  # XK_Alt_L
    0xA5: 0xFFEA,  # XK_Alt_R
    0xAD: 0x1008FF12,  # XF86AudioMute
    0xAE: 0x1008FF11,  # XF86AudioLowerVolume
    0xAF: 0x1008FF13,  # XF86AudioRaiseVolume
    0xB0: 0x1008FF17,  # XF86AudioNext
    0xB1: 0x1008FF16,  # XF86AudioPrev
    0xB3: 0x1008FF14,  # XF86AudioPlay
    0xBA: 0x003B,  # semicolon
    0xBB: 0x003D,  # equal
    0xBC: 0x002C,  # comma
    0xBD: 0x002D,  # minus
    0xBE: 0x002E,  # period
    0xBF: 0x002F,  # slash
    0xC0: 0x0060,  # grave
    0xDB: 0x005B,  # bracketleft
    0xDC: 0x005C,  # backslash
    0xDD: 0x005D,  # bracketright
    0xDE: 0x0027,  # apostrophe
}
for _d in range(10):
    VK_TO_X11_KEYSYM[0x30 + _d] = 0x0030 + _d
    VK_TO_X11_KEYSYM[0x60 + _d] = 0xFFB0 + _d  # XK_KP_0..XK_KP_9
for _i in range(26):
    # Use lowercase XK_a..XK_z so Ctrl+C / shortcuts don't imply Shift.
    VK_TO_X11_KEYSYM[0x41 + _i] = 0x0061 + _i
for _i in range(1, 25):
    VK_TO_X11_KEYSYM[0x6F + _i] = 0xFFBD + _i  # XK_F1(0xFFBE)..XK_F24(0xFFD5)

# Windows VK -> xdotool keysym name
VK_TO_XDOTOOL: dict[int, str] = {
    0x08: "BackSpace",
    0x09: "Tab",
    0x0D: "Return",
    0x10: "Shift_L",
    0x11: "Control_L",
    0x12: "Alt_L",
    0x13: "Pause",
    0x14: "Caps_Lock",
    0x1B: "Escape",
    0x20: "space",
    0x21: "Page_Up",
    0x22: "Page_Down",
    0x23: "End",
    0x24: "Home",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x2C: "Print",
    0x2D: "Insert",
    0x2E: "Delete",
    0x5B: "Super_L",
    0x5C: "Super_R",
    0x5D: "Menu",
    0x6A: "KP_Multiply",
    0x6B: "KP_Add",
    0x6C: "KP_Separator",
    0x6D: "KP_Subtract",
    0x6E: "KP_Decimal",
    0x6F: "KP_Divide",
    0x90: "Num_Lock",
    0x91: "Scroll_Lock",
    0x92: "KP_Equal",
    0xA0: "Shift_L",
    0xA1: "Shift_R",
    0xA2: "Control_L",
    0xA3: "Control_R",
    0xA4: "Alt_L",
    0xA5: "Alt_R",
    0xAD: "XF86AudioMute",
    0xAE: "XF86AudioLowerVolume",
    0xAF: "XF86AudioRaiseVolume",
    0xB0: "XF86AudioNext",
    0xB1: "XF86AudioPrev",
    0xB3: "XF86AudioPlay",
    0xBA: "semicolon",
    0xBB: "equal",
    0xBC: "comma",
    0xBD: "minus",
    0xBE: "period",
    0xBF: "slash",
    0xC0: "grave",
    0xDB: "bracketleft",
    0xDC: "backslash",
    0xDD: "bracketright",
    0xDE: "apostrophe",
}
for _d in range(10):
    VK_TO_XDOTOOL[0x30 + _d] = str(_d)
    VK_TO_XDOTOOL[0x60 + _d] = f"KP_{_d}"
for _i in range(26):
    VK_TO_XDOTOOL[0x41 + _i] = chr(ord("a") + _i)
for _i in range(1, 25):
    VK_TO_XDOTOOL[0x6F + _i] = f"F{_i}"

# Windows VK -> Linux evdev keycode (<linux/input-event-codes.h>) for ydotool
VK_TO_EVDEV: dict[int, int] = {
    0x1B: 1,    # KEY_ESC
    0x31: 2, 0x32: 3, 0x33: 4, 0x34: 5, 0x35: 6,
    0x36: 7, 0x37: 8, 0x38: 9, 0x39: 10, 0x30: 11,
    0xBD: 12,   # KEY_MINUS
    0xBB: 13,   # KEY_EQUAL
    0x08: 14,   # KEY_BACKSPACE
    0x09: 15,   # KEY_TAB
    0x51: 16, 0x57: 17, 0x45: 18, 0x52: 19, 0x54: 20,
    0x59: 21, 0x55: 22, 0x49: 23, 0x4F: 24, 0x50: 25,
    0xDB: 26,   # KEY_LEFTBRACE
    0xDD: 27,   # KEY_RIGHTBRACE
    0x0D: 28,   # KEY_ENTER
    0x11: 29, 0xA2: 29,  # KEY_LEFTCTRL
    0x41: 30, 0x53: 31, 0x44: 32, 0x46: 33, 0x47: 34,
    0x48: 35, 0x4A: 36, 0x4B: 37, 0x4C: 38,
    0xBA: 39,   # KEY_SEMICOLON
    0xDE: 40,   # KEY_APOSTROPHE
    0xC0: 41,   # KEY_GRAVE
    0x10: 42, 0xA0: 42,  # KEY_LEFTSHIFT
    0xDC: 43,   # KEY_BACKSLASH
    0x5A: 44, 0x58: 45, 0x43: 46, 0x56: 47, 0x42: 48, 0x4E: 49, 0x4D: 50,
    0xBC: 51,   # KEY_COMMA
    0xBE: 52,   # KEY_DOT
    0xBF: 53,   # KEY_SLASH
    0xA1: 54,   # KEY_RIGHTSHIFT
    0x6A: 55,   # KEY_KPASTERISK
    0x12: 56, 0xA4: 56,  # KEY_LEFTALT
    0x20: 57,   # KEY_SPACE
    0x14: 58,   # KEY_CAPSLOCK
    0x70: 59, 0x71: 60, 0x72: 61, 0x73: 62, 0x74: 63,
    0x75: 64, 0x76: 65, 0x77: 66, 0x78: 67, 0x79: 68,
    0x90: 69,   # KEY_NUMLOCK
    0x91: 70,   # KEY_SCROLLLOCK
    0x67: 71, 0x68: 72, 0x69: 73, 0x6D: 74,
    0x64: 75, 0x65: 76, 0x66: 77, 0x6B: 78,
    0x61: 79, 0x62: 80, 0x63: 81, 0x60: 82, 0x6E: 83,
    0x7A: 87,   # KEY_F11
    0x7B: 88,   # KEY_F12
    0xA3: 97,   # KEY_RIGHTCTRL
    0x6F: 98,   # KEY_KPSLASH
    0x2C: 99,   # KEY_SYSRQ
    0xA5: 100,  # KEY_RIGHTALT
    0x24: 102,  # KEY_HOME
    0x26: 103,  # KEY_UP
    0x21: 104,  # KEY_PAGEUP
    0x25: 105,  # KEY_LEFT
    0x27: 106,  # KEY_RIGHT
    0x23: 107,  # KEY_END
    0x28: 108,  # KEY_DOWN
    0x22: 109,  # KEY_PAGEDOWN
    0x2D: 110,  # KEY_INSERT
    0x2E: 111,  # KEY_DELETE
    0xAD: 113,  # KEY_MUTE
    0xAE: 114,  # KEY_VOLUMEDOWN
    0xAF: 115,  # KEY_VOLUMEUP
    0x92: 117,  # KEY_KPEQUAL
    0x13: 119,  # KEY_PAUSE
    0x6C: 121,  # KEY_KPCOMMA
    0x5B: 125,  # KEY_LEFTMETA
    0x5C: 126,  # KEY_RIGHTMETA
    0x5D: 127,  # KEY_COMPOSE
    0xB0: 163,  # KEY_NEXTSONG
    0xB3: 164,  # KEY_PLAYPAUSE
    0xB1: 165,  # KEY_PREVIOUSSONG
}


def resolve_vk(key: object) -> Optional[int]:
    """Resolve Android keycode (int), '0x..' Windows VK hex string, or key name to Windows VK."""
    if isinstance(key, bool):
        return None
    if isinstance(key, int):
        return ANDROID_KEYCODE_TO_VK.get(key, key)
    if isinstance(key, str):
        s = key.strip().upper()
        if not s:
            return None
        if s.startswith("VK_"):
            s = s[3:]
        if s in VK_MAP:
            return VK_MAP[s]
        if s.startswith("0X"):
            try:
                val = int(s, 16)
                return val if 0 <= val <= 0xFFFF else None
            except ValueError:
                return None
        if s.isdigit():
            return resolve_vk(int(s))
        if len(s) == 1:
            return ord(s)
    return None


def vk_to_x11_keysym(vk: int) -> Optional[int]:
    """Convert a Windows VK code into its X11 KeySym value."""
    ks = VK_TO_X11_KEYSYM.get(vk)
    if ks is not None:
        return ks
    if 0x20 <= vk <= 0x7E:
        return vk
    return None


def vk_to_xdotool(vk: int) -> Optional[str]:
    """Convert a Windows VK code into an xdotool keysym name."""
    name = VK_TO_XDOTOOL.get(vk)
    if name is not None:
        return name
    ks = vk_to_x11_keysym(vk)
    if ks is not None:
        return f"U{ks:04X}" if ks <= 0x10FFFF else None
    return None


def vk_to_evdev(vk: int) -> Optional[int]:
    """Convert a Windows VK code into a Linux evdev keycode."""
    return VK_TO_EVDEV.get(vk)
