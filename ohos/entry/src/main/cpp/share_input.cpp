#include "share_input.h"
#include "share_vnc.h"

#include <algorithm>
#include <cctype>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <string_view>
#include <unordered_map>
#include <vector>
#include <rfb/keysym.h>
#include <nlohmann/json.hpp>

namespace nn {
namespace {
using Json = nlohmann::json;

int FromVk(int vk)
{
    if (vk >= 0x30 && vk <= 0x39) return vk;
    if (vk >= 0x41 && vk <= 0x5a) return 'a' + vk - 0x41;
    if (vk >= 0x60 && vk <= 0x69) return XK_KP_0 + vk - 0x60;
    if (vk >= 0x70 && vk <= 0x7b) return XK_F1 + vk - 0x70;
    switch (vk) {
        case 0x08: return XK_BackSpace;
        case 0x09: return XK_Tab;
        case 0x0d: return XK_Return;
        case 0x10: case 0xa0: return XK_Shift_L;
        case 0xa1: return XK_Shift_R;
        case 0x11: case 0xa2: return XK_Control_L;
        case 0xa3: return XK_Control_R;
        case 0x12: case 0xa4: return XK_Alt_L;
        case 0xa5: return XK_Alt_R;
        case 0x13: return XK_Pause;
        case 0x14: return XK_Caps_Lock;
        case 0x1b: return XK_Escape;
        case 0x20: return XK_space;
        case 0x21: return XK_Page_Up;
        case 0x22: return XK_Page_Down;
        case 0x23: return XK_End;
        case 0x24: return XK_Home;
        case 0x25: return XK_Left;
        case 0x26: return XK_Up;
        case 0x27: return XK_Right;
        case 0x28: return XK_Down;
        case 0x2c: return XK_Print;
        case 0x2d: return XK_Insert;
        case 0x2e: return XK_Delete;
        case 0x5b: return XK_Super_L;
        case 0x5c: return XK_Super_R;
        case 0x5d: return XK_Menu;
        case 0x6a: return XK_KP_Multiply;
        case 0x6b: return XK_KP_Add;
        case 0x6c: return XK_KP_Separator;
        case 0x6d: return XK_KP_Subtract;
        case 0x6e: return XK_KP_Decimal;
        case 0x6f: return XK_KP_Divide;
        case 0x90: return XK_Num_Lock;
        case 0x91: return XK_Scroll_Lock;
        case 0x92: return XK_KP_Equal;
        // XFree86 audio keysyms are not declared in LibVNC's rfb/keysym.h.
        case 0xad: return 0x1008ff12;  // AudioMute
        case 0xae: return 0x1008ff11;  // AudioLowerVolume
        case 0xaf: return 0x1008ff13;  // AudioRaiseVolume
        case 0xb0: return 0x1008ff17;  // AudioNext
        case 0xb1: return 0x1008ff16;  // AudioPrev
        case 0xb3: return 0x1008ff14;  // AudioPlay
        case 0xba: return XK_semicolon;
        case 0xbb: return XK_equal;
        case 0xbc: return XK_comma;
        case 0xbd: return XK_minus;
        case 0xbe: return XK_period;
        case 0xbf: return XK_slash;
        case 0xc0: return XK_grave;
        case 0xdb: return XK_bracketleft;
        case 0xdc: return XK_backslash;
        case 0xdd: return XK_bracketright;
        case 0xde: return XK_apostrophe;
        default: return -1;
    }
}

int FromAndroid(int code)
{
    // Match host/win_input.py's Android keyboard mapping, keeping left/right modifiers distinct for VNC.
    if (code >= 7 && code <= 16) return FromVk(0x30 + code - 7);         // 0..9
    if (code >= 29 && code <= 54) return FromVk(0x41 + code - 29);       // A..Z
    if (code >= 131 && code <= 142) return FromVk(0x70 + code - 131);   // F1..F12
    if (code >= 144 && code <= 153) return FromVk(0x60 + code - 144);   // Numpad 0..9
    switch (code) {
        case 4: case 111: return FromVk(0x1b);  // Back / Escape
        case 19: return FromVk(0x26);  // D-pad up
        case 20: return FromVk(0x28);
        case 21: return FromVk(0x25);
        case 22: return FromVk(0x27);
        case 24: return FromVk(0xaf);  // Volume up/down
        case 25: return FromVk(0xae);
        case 55: return FromVk(0xbc);  // Comma
        case 56: return FromVk(0xbe);  // Period
        case 57: return FromVk(0xa4);  // Alt left/right
        case 58: return FromVk(0xa5);
        case 59: return FromVk(0xa0);  // Shift left/right
        case 60: return FromVk(0xa1);
        case 61: return FromVk(0x09);  // Tab
        case 62: return FromVk(0x20);  // Space
        case 66: case 160: return FromVk(0x0d);  // Enter / Numpad Enter
        case 67: return FromVk(0x08);  // Backspace (KEYCODE_DEL)
        case 68: return FromVk(0xc0);  // Grave
        case 69: return FromVk(0xbd);  // Minus
        case 70: return FromVk(0xbb);  // Equals
        case 71: return FromVk(0xdb);  // Left bracket
        case 72: return FromVk(0xdd);  // Right bracket
        case 73: return FromVk(0xdc);  // Backslash
        case 74: return FromVk(0xba);  // Semicolon
        case 75: return FromVk(0xde);  // Apostrophe
        case 76: return FromVk(0xbf);  // Slash
        case 82: return FromVk(0x5d);  // Menu
        case 92: return FromVk(0x21);  // Page Up/Down
        case 93: return FromVk(0x22);
        case 112: return FromVk(0x2e); // Forward delete
        case 113: return FromVk(0xa2); // Control left/right
        case 114: return FromVk(0xa3);
        case 115: return FromVk(0x14); // Caps lock
        case 116: return FromVk(0x91); // Scroll lock
        case 117: return FromVk(0x5b); // Meta left/right
        case 118: return FromVk(0x5c);
        case 120: return FromVk(0x2c); // Print screen
        case 121: return FromVk(0x13); // Pause
        case 122: return FromVk(0x24); // Home
        case 123: return FromVk(0x23); // End
        case 124: return FromVk(0x2d); // Insert
        case 143: return FromVk(0x90); // Num lock
        case 154: return FromVk(0x6f); // Numpad operators
        case 155: return FromVk(0x6a);
        case 156: return FromVk(0x6d);
        case 157: return FromVk(0x6b);
        case 158: return FromVk(0x6e);
        case 159: return FromVk(0x6c);
        case 161: return FromVk(0x92);
        default: return -1;  // An unknown Android key must not emit an unrelated Windows key.
    }
}

int ParseCode(std::string_view text, int base)
{
    int code = -1;
    const auto end = text.data() + text.size();
    const auto result = std::from_chars(text.data(), end, code, base);
    return result.ec == std::errc{} && result.ptr == end && code >= 0 && code <= 0xff ? code : -1;
}

int Translate(const Json &key)
{
    // JSON integers (or decimal strings) are Android KeyEvents; only hex strings carry raw VK values.
    if (key.is_number_integer()) {
        const auto code = key.get<double>();  // Range-check before narrowing either signed or unsigned JSON integers.
        return code >= 0 && code <= 0xff ? FromAndroid(static_cast<int>(code)) : -1;
    }
    if (!key.is_string()) return -1;
    auto s = key.get<std::string>();
    constexpr auto whitespace = " \t\r\n\v\f";
    const auto first = s.find_first_not_of(whitespace);
    if (first == std::string::npos) return -1;
    s = s.substr(first, s.find_last_not_of(whitespace) - first + 1);
    if (s.size() > 24) return -1;
    for (char &c : s) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    if (s.compare(0, 3, "VK_") == 0) s.erase(0, 3);
    if (s.empty()) return -1;
    if (s.size() == 1) return FromVk(s[0]);
    const std::string_view code = s;
    if (s.compare(0, 2, "0X") == 0) return FromVk(ParseCode(code.substr(2), 16));
    if (s[0] >= '0' && s[0] <= '9') return FromAndroid(ParseCode(code, 10));
    if (s[0] == 'F' && s.size() <= 3) {
        int f = ParseCode(code.substr(1), 10);
        return f >= 1 && f <= 12 ? FromVk(0x6f + f) : -1;
    }
    if (s.size() == 7 && s.compare(0, 6, "NUMPAD") == 0 && s[6] >= '0' && s[6] <= '9') {
        return XK_KP_0 + s[6] - '0';
    }
    static const std::unordered_map<std::string, int> codes = {
        {"BACKSPACE", 0x08}, {"BACK", 0x08}, {"TAB", 0x09}, {"ENTER", 0x0d}, {"RETURN", 0x0d},
        {"SHIFT", 0x10}, {"CTRL", 0x11}, {"CONTROL", 0x11}, {"ALT", 0x12}, {"CAPSLOCK", 0x14},
        {"ESC", 0x1b}, {"ESCAPE", 0x1b}, {"SPACE", 0x20}, {"PGUP", 0x21}, {"PAGEUP", 0x21},
        {"PGDN", 0x22}, {"PAGEDOWN", 0x22}, {"END", 0x23}, {"HOME", 0x24}, {"LEFT", 0x25},
        {"UP", 0x26}, {"RIGHT", 0x27}, {"DOWN", 0x28}, {"ARROWLEFT", 0x25}, {"ARROWUP", 0x26},
        {"ARROWRIGHT", 0x27}, {"ARROWDOWN", 0x28}, {"INSERT", 0x2d}, {"INS", 0x2d}, {"DEL", 0x2e},
        {"DELETE", 0x2e}, {"WIN", 0x5b}, {"META", 0x5b}, {"LSHIFT", 0xa0}, {"RSHIFT", 0xa1},
        {"LCTRL", 0xa2}, {"RCTRL", 0xa3}, {"LALT", 0xa4}, {"RALT", 0xa5},
        {"MENU", 0x12}, {"PAUSE", 0x13}, {"BREAK", 0x13}, {"CAPS", 0x14}, {"PRINTSCREEN", 0x2c},
        {"PRTSC", 0x2c}, {"SNAPSHOT", 0x2c}, {"SYSRQ", 0x2c}, {"LWIN", 0x5b}, {"RWIN", 0x5c}, {"APPS", 0x5d},
        {"NUMLOCK", 0x90}, {"NUM_LOCK", 0x90}, {"SCROLLLOCK", 0x91}, {"SCROLL_LOCK", 0x91},
        {"VOL_MUTE", 0xad}, {"MUTE", 0xad}, {"VOL_DOWN", 0xae}, {"VOLUME_DOWN", 0xae},
        {"VOL_UP", 0xaf}, {"VOLUME_UP", 0xaf}, {"MEDIA_NEXT", 0xb0}, {"MEDIA_PREV", 0xb1}, {"MEDIA_PLAY", 0xb3},
        {"SEMICOLON", 0xba}, {"EQUALS", 0xbb}, {"COMMA", 0xbc}, {"MINUS", 0xbd}, {"PERIOD", 0xbe},
        {"SLASH", 0xbf}, {"GRAVE", 0xc0}, {"LBRACKET", 0xdb}, {"BACKSLASH", 0xdc}, {"RBRACKET", 0xdd}, {"QUOTE", 0xde}
    };
    auto it = codes.find(s);
    return it != codes.end() ? FromVk(it->second) : -1;
}

double Number(const Json &msg, const char *key, double fallback)
{
    auto it = msg.find(key);
    if (it == msg.end() || !it->is_number()) return fallback;
    const double n = it->get<double>();
    return std::isfinite(n) ? n : fallback;
}
}

int ShareInput::Request()
{
    allowed_ = true;
    return 0;
}

int ShareInput::Status() const { return allowed_ ? 2 : 0; }

bool ShareInput::Key(bool down, int code)
{
    if (!allowed_) return false;
    if (vnc_.Key(static_cast<uint32_t>(code), down)) return true;
    Revoke();
    return false;
}

bool ShareInput::Pointer(int mask, bool motion)
{
    if (!allowed_) return false;
    if (vnc_.Pointer(x_, y_, mask, motion)) return true;
    Revoke();
    return false;
}

void ShareInput::Revoke()
{
    if (allowed_) vnc_.ReleaseInput();
    allowed_ = false;
    keys_.clear();
    buttons_ = 0;
    positioned_ = false;
}

void ShareInput::KeyAction(int code, const std::string &action, const Json &mods)
{
    if (!allowed_ || code < 0) return;
    if (action == "down") {
        if (Key(true, code)) keys_.insert(code);
    } else if (action == "up") {
        if (keys_.count(code) && Key(false, code)) keys_.erase(code);
    } else if (action == "tap" && !keys_.count(code)) {
        std::vector<int> temporary;
        if (mods.is_array() && mods.size() <= 8) {
            for (const auto &mod : mods) {
                int k = Translate(mod);
                const bool modifier = (k >= XK_Shift_L && k <= XK_Control_R) ||
                    k == XK_Alt_L || k == XK_Alt_R || k == XK_Super_L || k == XK_Super_R;
                if (!modifier) continue;
                if (k != code && !keys_.count(k) && Key(true, k)) {
                    keys_.insert(k);
                    temporary.push_back(k);
                }
            }
        }
        KeyAction(code, "down", nullptr);
        KeyAction(code, "up", nullptr);
        for (auto it = temporary.rbegin(); it != temporary.rend(); ++it) KeyAction(*it, "up", nullptr);
    }
}

void ShareInput::Text(const std::string &text)
{
    // Keep the text fallback compatible with VNC servers that map physical keys.
    if (text.size() > 256 || std::any_of(text.begin(), text.end(), [](unsigned char c) {
        return (c < 32 && c != '\n' && c != '\t') || c > 126;
    })) return;
    constexpr std::string_view plain = "`1234567890-=[]\\;',./";
    constexpr std::string_view shifted = "~!@#$%^&*()_+{}|:\"<>?";
    constexpr int vks[] = {0xc0, '1', '2', '3', '4', '5', '6', '7', '8', '9', '0', 0xbd, 0xbb,
        0xdb, 0xdd, 0xdc, 0xba, 0xde, 0xbc, 0xbe, 0xbf};
    for (const unsigned char c : text) {
        int code = -1;
        bool shift = c >= 'A' && c <= 'Z';
        if (c == '\n' || c == '\t' || c == ' ') {
            code = FromVk(c == '\n' ? 0x0d : c);
        } else if (std::isalpha(c)) {
            code = FromVk(std::toupper(c));
        } else {
            auto pos = plain.find(c);
            if (pos == std::string_view::npos) {
                pos = shifted.find(c);
                shift = true;
            }
            if (pos != std::string_view::npos) code = FromVk(vks[pos]);
        }
        KeyAction(code, "tap", shift ? Json::array({"SHIFT"}) : Json(nullptr));
    }
}

void ShareInput::Dispatch(const Json &msg, int width, int height)
{
    if (!allowed_ || width < 1 || height < 1) return;
    const auto type = msg.value("t", "");
    const auto action = msg.value("ev", "");
    if (type == "key") {
        const auto key = msg.find("k");
        if (key != msg.end()) KeyAction(Translate(*key), action == "" ? "tap" : action, msg.value("mods", Json{}));
    } else if (type == "text") {
        Text(msg.value("s", ""));
    } else if (type == "mouse_abs" || type == "mouse_rel" || type == "mouse_btn" || type == "wheel") {
        if (type == "mouse_abs") {
            const double nx = Number(msg, "nx", -1);
            const double ny = Number(msg, "ny", -1);
            if (nx < 0 || nx > 1 || ny < 0 || ny > 1) return;
            x_ = std::lround(nx * (width - 1));
            y_ = std::lround(ny * (height - 1));
            positioned_ = true;
        } else if (type == "mouse_rel") {
            if (!positioned_) { x_ = width / 2; y_ = height / 2; }
            x_ = std::lround(std::clamp(x_ + Number(msg, "dx", 0), 0.0, double(width - 1)));
            y_ = std::lround(std::clamp(y_ + Number(msg, "dy", 0), 0.0, double(height - 1)));
            positioned_ = true;
        }
        if (!positioned_) return;
        if (type == "wheel") {
            const auto wheel = [&](double delta, int negative, int positive) {
                if (delta == 0) return;
                const int steps = std::clamp(std::lround(std::min(std::abs(delta), 480.0) / 120.0), 1L, 4L);
                const int bit = delta < 0 ? negative : positive;
                for (int step = 0; step < steps && allowed_; ++step) {
                    if (Pointer(buttons_ | bit)) Pointer(buttons_);
                }
            };
            wheel(Number(msg, "dy", 0), 16, 8);
            wheel(Number(msg, "dx", 0), 32, 64);
            return;
        }
        if ((type == "mouse_rel") || (type == "mouse_abs" && (action.empty() || action == "move_abs" || action == "move"))) {
            Pointer(buttons_, true);
            return;
        }
        const auto b = action == "rightclick_abs" ? "right" : msg.value("btn", "left");
        const int button = b == "left" ? 1 : b == "middle" ? 2 : b == "right" ? 4 : 0;
        if (!button) return;
        const auto down = [&]() {
            if (!(buttons_ & button) && Pointer(buttons_ | button)) buttons_ |= button;
        };
        const auto up = [&]() {
            if ((buttons_ & button) && Pointer(buttons_ & ~button)) buttons_ &= ~button;
        };
        if (action == "down" || action == "down_abs" || action == "mouse_down") down();
        if (action == "up" || action == "up_abs" || action == "mouse_up") up();
        if (action == "click" || action == "click_abs" || action == "rightclick_abs") { down(); up(); }
        if (action == "dblclick" || action == "dblclick_abs") { down(); up(); down(); up(); }
    }
}
}
