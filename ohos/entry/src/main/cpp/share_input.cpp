#include "share_input.h"
#include "share_vnc.h"

#include <algorithm>
#include <cctype>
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
        case 0x2d: return XK_Insert;
        case 0x2e: return XK_Delete;
        case 0x5b: return XK_Super_L;
        case 0x5c: return XK_Super_R;
        case 0x6a: return XK_KP_Multiply;
        case 0x6b: return XK_KP_Add;
        case 0x6d: return XK_KP_Subtract;
        case 0x6e: return XK_KP_Decimal;
        case 0x6f: return XK_KP_Divide;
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

int Translate(const Json &key)
{
    if (key.is_number_integer()) return key >= 0 && key <= 255 ? FromVk(key.get<int>()) : -1;
    if (!key.is_string()) return -1;
    auto s = key.get<std::string>();
    if (s.empty() || s.size() > 24) return -1;
    for (char &c : s) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    if (s.size() == 1) return FromVk(s[0]);
    if (s[0] == 'F' && s.size() <= 3 && s.find_first_not_of("0123456789", 1) == std::string::npos) {
        int f = std::stoi(s.substr(1));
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
        {"LCTRL", 0xa2}, {"RCTRL", 0xa3}, {"LALT", 0xa4}, {"RALT", 0xa5}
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
