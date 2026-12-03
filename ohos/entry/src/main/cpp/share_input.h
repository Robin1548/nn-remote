#pragma once

#include <nlohmann/json_fwd.hpp>
#include <set>
#include <string>

namespace nn {
class ShareVnc;

class ShareInput {
public:
    explicit ShareInput(ShareVnc &vnc) : vnc_(vnc) {}
    int Request();
    int Status() const;
    void Revoke();
    void Dispatch(const nlohmann::json &msg, int width, int height);

private:
    bool Key(bool down, int code);
    bool Pointer(int mask, bool motion = false);
    void KeyAction(int code, const std::string &action, const nlohmann::json &mods);
    void Text(const std::string &text);
    ShareVnc &vnc_;
    bool allowed_ = false;
    std::set<int> keys_;
    int buttons_ = 0, x_ = 0, y_ = 0;
    bool positioned_ = false;
};
}
