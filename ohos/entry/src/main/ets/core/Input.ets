import { KeyCode, pointer } from '@kit.InputKit';

const keyMap: Map<number, number> = new Map<number, number>([
  [KeyCode.KEYCODE_DEL, 0x08], [KeyCode.KEYCODE_TAB, 0x09], [KeyCode.KEYCODE_ENTER, 0x0D],
  [KeyCode.KEYCODE_NUMPAD_ENTER, 0x0D], [KeyCode.KEYCODE_ESCAPE, 0x1B], [KeyCode.KEYCODE_SPACE, 0x20],
  [KeyCode.KEYCODE_PAGE_UP, 0x21], [KeyCode.KEYCODE_PAGE_DOWN, 0x22], [KeyCode.KEYCODE_MOVE_END, 0x23],
  [KeyCode.KEYCODE_MOVE_HOME, 0x24], [KeyCode.KEYCODE_DPAD_LEFT, 0x25], [KeyCode.KEYCODE_DPAD_UP, 0x26],
  [KeyCode.KEYCODE_DPAD_RIGHT, 0x27], [KeyCode.KEYCODE_DPAD_DOWN, 0x28], [KeyCode.KEYCODE_INSERT, 0x2D],
  [KeyCode.KEYCODE_FORWARD_DEL, 0x2E], [KeyCode.KEYCODE_META_LEFT, 0x5B], [KeyCode.KEYCODE_META_RIGHT, 0x5C],
  [KeyCode.KEYCODE_SHIFT_LEFT, 0xA0], [KeyCode.KEYCODE_SHIFT_RIGHT, 0xA1], [KeyCode.KEYCODE_CTRL_LEFT, 0xA2],
  [KeyCode.KEYCODE_CTRL_RIGHT, 0xA3], [KeyCode.KEYCODE_ALT_LEFT, 0xA4], [KeyCode.KEYCODE_ALT_RIGHT, 0xA5],
  [KeyCode.KEYCODE_CAPS_LOCK, 0x14], [KeyCode.KEYCODE_NUM_LOCK, 0x90], [KeyCode.KEYCODE_SCROLL_LOCK, 0x91],
  [KeyCode.KEYCODE_NUMPAD_MULTIPLY, 0x6A], [KeyCode.KEYCODE_NUMPAD_ADD, 0x6B],
  [KeyCode.KEYCODE_NUMPAD_SUBTRACT, 0x6D], [KeyCode.KEYCODE_NUMPAD_DOT, 0x6E], [KeyCode.KEYCODE_NUMPAD_DIVIDE, 0x6F],
  [KeyCode.KEYCODE_SEMICOLON, 0xBA], [KeyCode.KEYCODE_EQUALS, 0xBB], [KeyCode.KEYCODE_COMMA, 0xBC],
  [KeyCode.KEYCODE_MINUS, 0xBD], [KeyCode.KEYCODE_PERIOD, 0xBE], [KeyCode.KEYCODE_SLASH, 0xBF],
  [KeyCode.KEYCODE_GRAVE, 0xC0], [KeyCode.KEYCODE_LEFT_BRACKET, 0xDB], [KeyCode.KEYCODE_BACKSLASH, 0xDC],
  [KeyCode.KEYCODE_RIGHT_BRACKET, 0xDD], [KeyCode.KEYCODE_APOSTROPHE, 0xDE]
]);

export function windowsKey(code: number): number {
  if (code >= KeyCode.KEYCODE_A && code <= KeyCode.KEYCODE_Z) return 0x41 + code - KeyCode.KEYCODE_A;
  if (code >= KeyCode.KEYCODE_0 && code <= KeyCode.KEYCODE_9) return 0x30 + code - KeyCode.KEYCODE_0;
  if (code >= KeyCode.KEYCODE_F1 && code <= KeyCode.KEYCODE_F12) return 0x70 + code - KeyCode.KEYCODE_F1;
  if (code >= KeyCode.KEYCODE_NUMPAD_0 && code <= KeyCode.KEYCODE_NUMPAD_9) return 0x60 + code - KeyCode.KEYCODE_NUMPAD_0;
  return keyMap.get(code) ?? 0;
}

const cursorStyles: pointer.PointerStyle[] = [
  pointer.PointerStyle.DEFAULT, pointer.PointerStyle.TEXT_CURSOR, pointer.PointerStyle.RUNNING,
  pointer.PointerStyle.CROSS, pointer.PointerStyle.NORTH, pointer.PointerStyle.NORTH_WEST_SOUTH_EAST,
  pointer.PointerStyle.NORTH_EAST_SOUTH_WEST, pointer.PointerStyle.RESIZE_LEFT_RIGHT, pointer.PointerStyle.RESIZE_UP_DOWN,
  pointer.PointerStyle.MOVE, pointer.PointerStyle.CURSOR_FORBID, pointer.PointerStyle.HAND_POINTING,
  pointer.PointerStyle.RUNNING, pointer.PointerStyle.HELP
];

export function cursorStyle(id: number): pointer.PointerStyle {
  return cursorStyles[id] ?? pointer.PointerStyle.DEFAULT;
}
