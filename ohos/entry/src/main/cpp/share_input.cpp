#include "share_input.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <string_view>
#include <unordered_map>
#include <vector>
#include <multimodalinput/oh_input_manager.h>
#include <multimodalinput/oh_key_code.h>
#include <nlohmann/json.hpp>

namespace nn {
namespace {
using Json = nlohmann::json;

int FromVk(int vk)
{
    if (vk >= 0x30 && vk <= 0x39) return KEYCODE_0 + vk - 0x30;
    if (vk >= 0x41 && vk <= 0x5a) return KEYCODE_A + vk - 0x41;
    if (vk >= 0x60 && vk <= 0x69) return KEYCODE_NUMPAD_0 + vk - 0x60;
    if (vk >= 0x70 && vk <= 0x7b) return KEYCODE_F1 + vk - 0x70;
    switch (vk) {
        case 0x08: return KEYCODE_DEL;
        case 0x09: return KEYCODE_TAB;
        case 0x0d: return KEYCODE_ENTER;
        case 0x10: case 0xa0: return KEYCODE_SHIFT_LEFT;
        case 0xa1: return KEYCODE_SHIFT_RIGHT;
        case 0x11: case 0xa2: return KEYCODE_CTRL_LEFT;
        case 0xa3: return KEYCODE_CTRL_RIGHT;
        case 0x12: case 0xa4: return KEYCODE_ALT_LEFT;
        case 0xa5: return KEYCODE_ALT_RIGHT;
        case 0x14: return KEYCODE_CAPS_LOCK;
        case 0x1b: return KEYCODE_ESCAPE;
        case 0x20: return KEYCODE_SPACE;
        case 0x21: return KEYCODE_PAGE_UP;
        case 0x22: return KEYCODE_PAGE_DOWN;
        case 0x23: return KEYCODE_MOVE_END;
        case 0x24: return KEYCODE_MOVE_HOME;
        case 0x25: return KEYCODE_DPAD_LEFT;
        case 0x26: return KEYCODE_DPAD_UP;
        case 0x27: return KEYCODE_DPAD_RIGHT;
        case 0x28: return KEYCODE_DPAD_DOWN;
        case 0x2d: return KEYCODE_INSERT;
        case 0x2e: return KEYCODE_FORWARD_DEL;
        case 0x5b: return KEYCODE_META_LEFT;
        case 0x5c: return KEYCODE_META_RIGHT;
        case 0x6a: return KEYCODE_NUMPAD_MULTIPLY;
        case 0x6b: return KEYCODE_NUMPAD_ADD;
        case 0x6d: return KEYCODE_NUMPAD_SUBTRACT;
        case 0x6e: return KEYCODE_NUMPAD_DOT;
        case 0x6f: return KEYCODE_NUMPAD_DIVIDE;
        case 0xba: return KEYCODE_SEMICOLON;
        case 0xbb: return KEYCODE_EQUALS;
        case 0xbc: return KEYCODE_COMMA;
        case 0xbd: return KEYCODE_MINUS;
        case 0xbe: return KEYCODE_PERIOD;
        case 0xbf: return KEYCODE_SLASH;
        case 0xc0: return KEYCODE_GRAVE;
        case 0xdb: return KEYCODE_LEFT_BRACKET;
        case 0xdc: return KEYCODE_BACKSLASH;
        case 0xdd: return KEYCODE_RIGHT_BRACKET;
        case 0xde: return KEYCODE_APOSTROPHE;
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
        return KEYCODE_NUMPAD_0 + s[6] - '0';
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
    const int result = OH_Input_RequestInjection([](Input_InjectionStatus) {});
    if (result == INPUT_SUCCESS || result == INPUT_INJECTION_AUTHORIZING || result == INPUT_INJECTION_AUTHORIZED) {
        requested_ = true;
    }
    return result;
}

int ShareInput::Status() const
{
    Input_InjectionStatus status = UNAUTHORIZED;
    return requested_ && OH_Input_QueryAuthorizedStatus(&status) == INPUT_SUCCESS ? status : UNAUTHORIZED;
}

bool ShareInput::Key(int action, int code)
{
    auto *event = OH_Input_CreateKeyEvent();
    if (!event) return false;
    OH_Input_SetKeyEventAction(event, action);
    OH_Input_SetKeyEventKeyCode(event, code);
    const auto result = OH_Input_InjectKeyEvent(event);
    OH_Input_DestroyKeyEvent(&event);
    return result == INPUT_SUCCESS;
}

bool ShareInput::Mouse(int action, int button, int axis, float amount)
{
    auto *event = OH_Input_CreateMouseEvent();
    if (!event) return false;
    OH_Input_SetMouseEventAction(event, action);
    OH_Input_SetMouseEventButton(event, button);
    OH_Input_SetMouseEventDisplayX(event, x_);
    OH_Input_SetMouseEventDisplayY(event, y_);
    if (axis >= 0) {
        OH_Input_SetMouseEventAxisType(event, axis);
        OH_Input_SetMouseEventAxisValue(event, amount);
    }
    const auto result = OH_Input_InjectMouseEvent(event);
    OH_Input_DestroyMouseEvent(&event);
    return result == INPUT_SUCCESS;
}

void ShareInput::Revoke()
{
    if (Status() == AUTHORIZED) {
        for (auto it = keys_.rbegin(); it != keys_.rend(); ++it) Key(KEY_ACTION_UP, *it);
        for (int button : buttons_) Mouse(MOUSE_ACTION_BUTTON_UP, button);
    }
    if (requested_) OH_Input_CancelInjection();
    requested_ = false;
    keys_.clear();
    buttons_.clear();
    positioned_ = false;
}

void ShareInput::KeyAction(int code, const std::string &action, const Json &mods)
{
    if (code < 0) return;
    if (action == "down") {
        if (Key(KEY_ACTION_DOWN, code)) keys_.insert(code);
    } else if (action == "up") {
        if (keys_.count(code) && Key(KEY_ACTION_UP, code)) keys_.erase(code);
    } else if (action == "tap" && !keys_.count(code)) {
        std::vector<int> temporary;
        if (mods.is_array() && mods.size() <= 8) {
            for (const auto &mod : mods) {
                int k = Translate(mod);
                const bool modifier = (k >= KEYCODE_CTRL_LEFT && k <= KEYCODE_CTRL_RIGHT) ||
                    (k >= KEYCODE_ALT_LEFT && k <= KEYCODE_SHIFT_RIGHT) ||
                    (k >= KEYCODE_META_LEFT && k <= KEYCODE_META_RIGHT);
                if (!modifier) continue;
                if (k != code && !keys_.count(k) && Key(KEY_ACTION_DOWN, k)) {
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
    // The public injection API accepts key codes. Limit the text fallback to ASCII keyboard input.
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
    if (Status() != AUTHORIZED) return;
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
            positioned_ = Mouse(MOUSE_ACTION_MOVE, MOUSE_BUTTON_NONE) || positioned_;
        } else if (type == "mouse_rel") {
            if (!positioned_) { x_ = width / 2; y_ = height / 2; }
            x_ = std::lround(std::clamp(x_ + Number(msg, "dx", 0), 0.0, double(width - 1)));
            y_ = std::lround(std::clamp(y_ + Number(msg, "dy", 0), 0.0, double(height - 1)));
            positioned_ = Mouse(MOUSE_ACTION_MOVE, MOUSE_BUTTON_NONE) || positioned_;
        }
        if (!positioned_) return;
        if (type == "wheel") {
            const float dy = std::clamp(Number(msg, "dy", 0) / -120.0, -4.0, 4.0);
            const float dx = std::clamp(Number(msg, "dx", 0) / 120.0, -4.0, 4.0);
            if (dy != 0) Mouse(MOUSE_ACTION_AXIS_UPDATE, MOUSE_BUTTON_NONE, MOUSE_AXIS_SCROLL_VERTICAL, dy);
            if (dx != 0) Mouse(MOUSE_ACTION_AXIS_UPDATE, MOUSE_BUTTON_NONE, MOUSE_AXIS_SCROLL_HORIZONTAL, dx);
            return;
        }
        const auto b = action == "rightclick_abs" ? "right" : msg.value("btn", "left");
        int button = b == "left" ? MOUSE_BUTTON_LEFT : b == "right" ? MOUSE_BUTTON_RIGHT :
            b == "middle" ? MOUSE_BUTTON_MIDDLE : MOUSE_BUTTON_NONE;
        if (button == MOUSE_BUTTON_NONE) return;
        auto down = [&]() {
            if (!buttons_.count(button) && Mouse(MOUSE_ACTION_BUTTON_DOWN, button)) buttons_.insert(button);
        };
        auto up = [&]() {
            if (buttons_.count(button) && Mouse(MOUSE_ACTION_BUTTON_UP, button)) buttons_.erase(button);
        };
        if (action == "down" || action == "down_abs" || action == "mouse_down") down();
        if (action == "up" || action == "up_abs" || action == "mouse_up") up();
        if (action == "click" || action == "click_abs" || action == "rightclick_abs") { down(); up(); }
        if (action == "dblclick" || action == "dblclick_abs") { down(); up(); down(); up(); }
    }
}
}
