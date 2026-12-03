#include "../entry/src/main/cpp/share_input.h"
#include "../entry/src/main/cpp/share_vnc.h"

#include <iostream>
#include <string_view>
#include <utility>
#include <vector>
#include <nlohmann/json.hpp>
#include <rfb/keysym.h>

namespace {
using KeyEvent = std::pair<uint32_t, bool>;
std::vector<KeyEvent> sent;
}

// Replace only the VNC transport so the test exercises the real JSON dispatcher.
namespace nn {
ShareVnc::~ShareVnc() = default;
bool ShareVnc::Key(uint32_t keysym, bool down)
{
    sent.emplace_back(keysym, down);
    return true;
}
bool ShareVnc::Pointer(int, int, int, bool) { return true; }
void ShareVnc::ReleaseInput() {}
}

int main()
{
    nn::ShareVnc vnc;
    nn::ShareInput input(vnc);
    const auto dispatch = [&](std::string_view message) {
        input.Dispatch(nlohmann::json::parse(message), 1920, 1080);
    };
    const auto expect = [](std::string_view message, const std::vector<KeyEvent> &events) {
        if (sent == events) return true;
        std::cerr << "Unexpected VNC keys for " << message << ':';
        for (const auto &[key, down] : sent) std::cerr << " 0x" << std::hex << key << (down ? " down" : " up");
        std::cerr << '\n';
        return false;
    };

    constexpr std::string_view enterDown = R"({"t":"key","k":66,"ev":"down"})";
    dispatch(enterDown);
    if (!expect("input before authorization", {})) return 1;
    input.Request();
    dispatch(enterDown);
    if (!expect(enterDown, {{XK_Return, true}})) return 1;
    dispatch(R"({"t":"key","k":66,"ev":"up"})");
    if (!expect("Android Enter down and up", {{XK_Return, true}, {XK_Return, false}})) return 1;

    const std::pair<std::string_view, uint32_t> taps[] = {
        {R"({"t":"key","k":29,"ev":"tap"})", XK_a},
        {R"({"t":"key","k":7})", XK_0},
        {R"({"t":"key","k":60})", XK_Shift_R},
        {R"({"t":"key","k":123})", XK_End},
        {R"({"t":"key","k":142})", XK_F12},
        {R"({"t":"key","k":145})", XK_KP_1},
        {R"({"t":"key","k":"66"})", XK_Return},
        {R"({"t":"key","k":"0x42"})", XK_b},
        {R"({"t":"key","k":"0X31"})", XK_1},
        {R"({"t":"key","k":" vk_return "})", XK_Return},
        {R"({"t":"key","k":"VK_NUMLOCK"})", XK_Num_Lock},
        {R"({"t":"key","k":"a"})", XK_a},
        {R"({"t":"key","k":"5"})", XK_5},
    };
    for (const auto &[message, key] : taps) {
        sent.clear();
        dispatch(message);
        if (!expect(message, {{key, true}, {key, false}})) return 1;
    }

    for (const auto message : {
        R"({"t":"key","k":27})",  // Android Camera is not the Windows VK for Escape.
        R"({"t":"key","k":18446744073709551615})",
        R"({"t":"key","k":-1})",
        R"({"t":"key","k":66.0})",
        R"({"t":"key","k":true})",
        R"({"t":"key","k":"0x"})",
        R"({"t":"key","k":"0x42ZZ"})",
        R"({"t":"key","k":"0x10031"})",
        R"({"t":"key","k":"66BAD"})",
    }) {
        sent.clear();
        dispatch(message);
        if (!expect(message, {})) return 1;
    }
}
