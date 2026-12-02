#pragma once

#include <nlohmann/json_fwd.hpp>
#include <set>

namespace nn {
class ShareInput {
public:
    int Request();
    int Status() const;
    void Revoke();
    void Dispatch(const nlohmann::json &msg, int width, int height);

private:
    bool Key(int action, int code);
    bool Mouse(int action, int button, int axis = -1, float amount = 0);
    void KeyAction(int code, const std::string &action, const nlohmann::json &mods);
    void Text(const std::string &text);
    bool requested_ = false;
    std::set<int> keys_;
    std::set<int> buttons_;
    int x_ = 0;
    int y_ = 0;
    bool positioned_ = false;
};
}
