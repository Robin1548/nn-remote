#include "share.h"
#include "share_input.h"
#include "share_vnc.h"
#include "web_assets.h"

#include <arpa/inet.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <sys/random.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>
#include <multimedia/image_framework/image/image_packer_native.h>
#include <multimedia/image_framework/image/pixelmap_native.h>
#include <httplib.h>
#include <nlohmann/json.hpp>

namespace {
using Json = nlohmann::json;
using Clock = std::chrono::steady_clock;
using Request = httplib::Request;
using Response = httplib::Response;
using Socket = httplib::ws::WebSocket;
using namespace std::chrono_literals;
constexpr int PORT = 48080;
constexpr int FPS = 15;
constexpr int MAX_FRAME_EDGE = 1920;
constexpr size_t HEADER = 26;
constexpr size_t MAX_JPEG = 2 * 1024 * 1024;
constexpr int STARTING = 1;
constexpr int LIVE = 2;
constexpr int ENDED = 3;

struct Lan {
    std::string ip;
    uint32_t address;
    uint32_t netmask;
};

bool PrivateIp(uint32_t ip)
{
    return (ip >> 24) == 10 || (ip >> 20) == 0xac1 || (ip >> 16) == 0xc0a8;
}

std::vector<Lan> LocalNetworks()
{
    struct ifaddrs *list = nullptr;
    if (getifaddrs(&list) != 0) return {};
    std::vector<Lan> result;
    for (auto *it = list; it; it = it->ifa_next) {
        if (!it->ifa_addr || !it->ifa_netmask || it->ifa_addr->sa_family != AF_INET ||
            !(it->ifa_flags & IFF_UP) || !(it->ifa_flags & IFF_BROADCAST) ||
            it->ifa_flags & (IFF_LOOPBACK | IFF_POINTOPOINT)) continue;
        const auto *addr = reinterpret_cast<sockaddr_in *>(it->ifa_addr);
        const auto *mask = reinterpret_cast<sockaddr_in *>(it->ifa_netmask);
        const uint32_t ip = ntohl(addr->sin_addr.s_addr);
        const uint32_t netmask = ntohl(mask->sin_addr.s_addr);
        char text[INET_ADDRSTRLEN]{};
        if (!PrivateIp(ip) || !netmask || !inet_ntop(AF_INET, &addr->sin_addr, text, sizeof(text))) continue;
        result.push_back({text, ip, netmask});
    }
    freeifaddrs(list);
    return result;
}

std::string NewToken()
{
    std::array<uint8_t, 32> bytes{};
    if (getrandom(bytes.data(), bytes.size(), 0) != static_cast<ssize_t>(bytes.size())) return {};
    constexpr char hex[] = "0123456789abcdef";
    std::string token;
    token.reserve(bytes.size() * 2);
    for (uint8_t n : bytes) {
        token.push_back(hex[n >> 4]);
        token.push_back(hex[n & 15]);
    }
    return token;
}

void Put16(std::string &s, size_t at, unsigned value)
{
    s[at] = static_cast<char>(value >> 8);
    s[at + 1] = static_cast<char>(value);
}

void Put32(std::string &s, size_t at, uint32_t value)
{
    Put16(s, at, value >> 16);
    Put16(s, at + 2, value);
}

void Reply(Response &res, const Json &object)
{
    res.set_content(object.dump(), "application/json");
}

struct Frame {
    uint32_t seq = 0;
    std::string packet;
};

struct RgbaFrame {
    int width = 0, height = 0;
    std::vector<uint8_t> bytes;
};

class Share {
public:
    ~Share() { Stop(); }

    int Start(std::string password)
    {
        Stop();
        networks_ = LocalNetworks();
        if (networks_.empty()) return -2;
        token_ = NewToken();
        if (token_.empty()) return -3;
        server_ = std::make_unique<httplib::Server>();
        ConfigureHttp();
        if (!server_->bind_to_port("0.0.0.0", PORT)) {
            Stop();
            return -4;
        }
        error_ = 0;
        frameError_ = 0;
        frameStage_ = 0;
        phase_ = STARTING;
        running_ = true;
        serving_ = std::thread([this]() {
            server_->listen_after_bind();
            if (running_) CaptureEnded(-5);
        });
        encoding_ = std::thread([this] { EncodeLoop(); });
        vnc_.Start(std::move(password), [this](const uint8_t *rgbx, int w, int h) { return QueueFrame(rgbx, w, h); },
            [this](int error) { CaptureEnded(error); });
        return 0;
    }

    void Stop()
    {
        running_ = false;
        phase_ = 0;
        ForgetFrame();
        {
            std::lock_guard lock(rawMutex_);
            rawReady_ = false;
        }
        rawChanged_.notify_all();
        RevokeInput();
        if (server_) server_->stop();
        vnc_.Stop();
        if (encoding_.joinable()) encoding_.join();
        if (serving_.joinable()) serving_.join();
        pending_ = {};
        rawReady_ = false;
        server_.reset();
        token_.clear();
        networks_.clear();
        lastEncode_ = {};
        seq_ = 0;
        width_ = height_ = captureWidth_ = 0;
        error_ = frameError_ = frameStage_ = 0;
    }

    int AllowInput()
    {
        std::lock_guard lock(inputMutex_);
        if (!CanControl()) return -7;
        return input_.Request();
    }

    void RevokeInput()
    {
        std::lock_guard lock(inputMutex_);
        input_.Revoke();
    }

    Json Status()
    {
        const bool hasFrame = CurrentFrame() != nullptr;
        std::lock_guard lock(inputMutex_);
        return {{"phase", phase_.load()}, {"error", error_.load()}, {"frameError", frameError_.load()},
            {"hasFrame", hasFrame}, {"controller", controller_.load()}, {"input", input_.Status()},
            {"frameStage", frameStage_.load()}};
    }

    Json StartResult(int code) const
    {
        return {{"code", code}, {"token", code == 0 ? token_ : ""}, {"lan", code == 0 ? Addresses() : Json::array()}};
    }

private:
    Json Addresses() const
    {
        auto array = Json::array();
        for (const auto &lan : networks_) array.push_back(lan.ip);
        return array;
    }

    bool SameLan(const Request &req) const
    {
        in_addr addr{};
        if (inet_pton(AF_INET, req.remote_addr.c_str(), &addr) != 1) return false;
        const uint32_t ip = ntohl(addr.s_addr);
        if (!PrivateIp(ip)) return false;
        return std::any_of(networks_.begin(), networks_.end(), [&](const Lan &lan) {
            return req.local_addr == lan.ip && (ip & lan.netmask) == (lan.address & lan.netmask);
        });
    }

    bool Authenticated(const Request &req) const
    {
        const auto supplied = req.has_header("X-NN-Token") ? req.get_header_value("X-NN-Token") :
            req.get_param_value("token");
        if (token_.empty() || supplied.size() != token_.size()) return false;
        unsigned char diff = 0;
        for (size_t i = 0; i < token_.size(); ++i) diff |= supplied[i] ^ token_[i];
        return diff == 0;
    }

    bool CanControl() const
    {
        return running_ && controller_ && phase_ == LIVE && hasFrame_;
    }

    std::shared_ptr<const Frame> CurrentFrame()
    {
        std::lock_guard lock(frameMutex_);
        return phase_ == LIVE ? frame_ : nullptr;
    }

    std::shared_ptr<const Frame> WaitFrame(uint32_t seq)
    {
        std::unique_lock lock(frameMutex_);
        frameChanged_.wait_for(lock, 200ms, [&]() {
            return !running_ || phase_ == ENDED || (frame_ && frame_->seq != seq);
        });
        if (!running_ || phase_ != LIVE || !frame_ || frame_->seq == seq) return nullptr;
        return frame_;
    }

    void ForgetFrame()
    {
        {
            std::lock_guard lock(frameMutex_);
            frame_.reset();
            hasFrame_ = false;
        }
        frameChanged_.notify_all();
    }

    void CaptureEnded(int error)
    {
        if (!running_) return;
        error_ = error;
        {
            std::lock_guard lock(rawMutex_);
            phase_ = ENDED;
        }
        rawChanged_.notify_all();
        ForgetFrame();
        RevokeInput();
    }

    bool QueueFrame(const uint8_t *rgbx, int w, int h)
    {
        if (!running_ || phase_ == ENDED) return false;
        const auto now = Clock::now();
        if (now - lastEncode_ < (viewers_ > 0 ? 1000ms / FPS : 450ms)) return false;
        lastEncode_ = now;
        const auto longest = std::max(w, h);
        const auto limited = std::min(MAX_FRAME_EDGE, longest);
        const auto outW = std::max(1, w * limited / longest);
        const auto outH = std::max(1, h * limited / longest);
        width_ = w;
        height_ = h;
        captureWidth_ = outW;
        int expected = STARTING;
        phase_.compare_exchange_strong(expected, LIVE);
        {
            // One waiting frame. A slower encoder always picks up the newest capture.
            std::lock_guard lock(rawMutex_);
            pending_.width = outW;
            pending_.height = outH;
            pending_.bytes.resize(static_cast<size_t>(outW) * outH * 4);
            const auto copyPixel = [](uint8_t *dest, const uint8_t *src) {
                dest[0] = src[0];
                dest[1] = src[1];
                dest[2] = src[2];
                dest[3] = 255; // VNC's fourth byte is padding, not alpha.
            };
            auto *dest = pending_.bytes.data();
            if (outW == w && outH == h) {
                // Copy at native resolution without per-pixel resampling.
                for (size_t i = 0; i < pending_.bytes.size(); i += 4) {
                    copyPixel(dest + i, rgbx + i);
                }
            } else {
                for (int y = 0; y < outH; ++y) {
                    const auto *row = rgbx + static_cast<size_t>(y * h / outH) * w * 4;
                    for (int x = 0; x < outW; ++x, dest += 4) {
                        copyPixel(dest, row + (x * w / outW) * 4);
                    }
                }
            }
            rawReady_ = true;
        }
        rawChanged_.notify_one();
        return true;
    }

    void EncodeLoop()
    {
        RgbaFrame local;
        std::vector<uint8_t> jpeg(MAX_JPEG);
        for (;;) {
            {
                std::unique_lock lock(rawMutex_);
                rawChanged_.wait(lock, [&] { return !running_ || phase_ == ENDED || rawReady_; });
                if (!running_ || phase_ == ENDED) return;
                rawReady_ = false;
                std::swap(local, pending_);
            }
            Encode(local, jpeg);
        }
    }

    void FrameError(int stage, int error)
    {
        frameStage_ = stage;
        frameError_ = error;
    }

    void Encode(RgbaFrame &raw, std::vector<uint8_t> &jpeg)
    {
        OH_Pixelmap_InitializationOptions *rawOpt = nullptr;
        auto code = OH_PixelmapInitializationOptions_Create(&rawOpt);
        const std::unique_ptr<OH_Pixelmap_InitializationOptions, decltype(&OH_PixelmapInitializationOptions_Release)>
            init(rawOpt, OH_PixelmapInitializationOptions_Release);
        if (code == IMAGE_SUCCESS) code = OH_PixelmapInitializationOptions_SetWidth(rawOpt, raw.width);
        if (code == IMAGE_SUCCESS) code = OH_PixelmapInitializationOptions_SetHeight(rawOpt, raw.height);
        if (code == IMAGE_SUCCESS) code = OH_PixelmapInitializationOptions_SetSrcPixelFormat(rawOpt, PIXEL_FORMAT_RGBA_8888);
        if (code == IMAGE_SUCCESS) code = OH_PixelmapInitializationOptions_SetPixelFormat(rawOpt, PIXEL_FORMAT_RGBA_8888);
        if (code == IMAGE_SUCCESS) code = OH_PixelmapInitializationOptions_SetAlphaType(rawOpt, PIXELMAP_ALPHA_TYPE_OPAQUE);
        OH_PixelmapNative *image = nullptr;
        if (code == IMAGE_SUCCESS) code = OH_PixelmapNative_CreatePixelmap(raw.bytes.data(), raw.bytes.size(), rawOpt, &image);
        const std::unique_ptr<OH_PixelmapNative, decltype(&OH_PixelmapNative_Release)> map(image, OH_PixelmapNative_Release);
        if (code != IMAGE_SUCCESS || !image) { FrameError(1, code ? code : -2); return; }
        OH_ImagePackerNative *imagePacker = nullptr;
        code = OH_ImagePackerNative_Create(&imagePacker);
        const std::unique_ptr<OH_ImagePackerNative, decltype(&OH_ImagePackerNative_Release)> packer(imagePacker,
            OH_ImagePackerNative_Release);
        OH_PackingOptions *imageOptions = nullptr;
        if (code == IMAGE_SUCCESS) code = OH_PackingOptions_Create(&imageOptions);
        const std::unique_ptr<OH_PackingOptions, decltype(&OH_PackingOptions_Release)> options(imageOptions,
            OH_PackingOptions_Release);
        char jpegMime[] = "image/jpeg";
        Image_MimeType mime{jpegMime, sizeof(jpegMime) - 1};
        if (code == IMAGE_SUCCESS) code = OH_PackingOptions_SetMimeType(options.get(), &mime);
        if (code == IMAGE_SUCCESS) code = OH_PackingOptions_SetQuality(options.get(), 65);
        if (code != IMAGE_SUCCESS || !packer || !options) { FrameError(2, code ? code : -5); return; }
        size_t size = jpeg.size();
        code = OH_ImagePackerNative_PackToDataFromPixelmap(packer.get(), options.get(), map.get(), jpeg.data(), &size);
        if (code != IMAGE_SUCCESS || !size || size > jpeg.size()) { FrameError(3, code ? code : -6); return; }
        FrameError(0, 0);
        auto frame = std::make_shared<Frame>();
        frame->packet.resize(HEADER);
        frame->packet.replace(0, 4, "NNF2", 4);
        frame->seq = ++seq_;
        Put32(frame->packet, 4, frame->seq);
        Put16(frame->packet, 8, width_);
        Put16(frame->packet, 10, height_);
        Put16(frame->packet, 12, raw.width);
        Put16(frame->packet, 14, raw.height);
        frame->packet[21] = 2;
        Put32(frame->packet, 22, static_cast<uint32_t>(size));
        frame->packet.append(reinterpret_cast<const char *>(jpeg.data()), size);
        {
            std::lock_guard frameLock(frameMutex_);
            if (!running_ || phase_ != LIVE) return;
            frame_ = std::move(frame);
            hasFrame_ = true;
        }
        frameChanged_.notify_all();
    }

    Json Info() const
    {
        const Json display = {{"index", 0}, {"name", "开鸿主屏"}, {"primary", true},
            {"width", width_.load()}, {"height", height_.load()}, {"x", 0}, {"y", 0}};
        return {{"ok", true}, {"hostname", "开鸿"}, {"platform", "openharmony"}, {"ips", Addresses()},
            {"agent_http_port", PORT}, {"sunshine_port", 0}, {"displays", Json::array({display})},
            {"p2p", {{"enabled", false}}}, {"stream", {{"fps", FPS}, {"max_width", captureWidth_.load()},
                {"quality", 65}, {"display_index", 0}}}};
    }

    void Control(Socket &ws)
    {
        {
            std::lock_guard lock(inputMutex_);
            if (controller_) {
                ws.close(httplib::ws::CloseStatus::PolicyViolation, "Controller already connected");
                return;
            }
            controller_ = true;
        }
        ws.set_read_timeout(200ms);
        std::string payload;
        auto lastActivity = Clock::now();
        while (running_ && phase_ != ENDED && ws.is_open() && Clock::now() - lastActivity < 8s) {
            const auto read = ws.read(payload);
            if (read == httplib::ws::ReadResult::Timeout) {
                if (!CanControl()) RevokeInput();
                continue;
            }
            if (!read) break;
            try {
                const auto msg = Json::parse(payload, nullptr, false);
                if (!msg.is_object() || !msg.contains("t") || !msg["t"].is_string()) continue;
                lastActivity = Clock::now();
                const auto &type = msg["t"];
                if (type == "ping") {
                    bool authorized = false;
                    {
                        std::lock_guard lock(inputMutex_);
                        authorized = CanControl() && input_.Status() == 2;
                    }
                    if (!ws.send(Json{{"t", "pong"}, {"ts", msg.value("ts", Json{})}, {"fps_cap", FPS},
                        {"fps", viewers_ > 0 && hasFrame_ ? FPS : 0}, {"cap_ok", hasFrame_.load()},
                        {"input_allowed", authorized}}.dump())) break;
                } else if (type == "stream_cfg") {
                    if (!ws.send(Json{{"t", "cfg_ack"}, {"fps", FPS}, {"max_width", captureWidth_.load()},
                        {"display_index", 0}, {"quality", 65}}.dump())) break;
                } else if (type == "p2p_offer") {
                    if (!ws.send(R"({"t":"p2p_answer","ok":false})")) break;
                } else {
                    std::lock_guard lock(inputMutex_);
                    if (CanControl()) input_.Dispatch(msg, width_, height_);
                    else input_.Revoke();
                }
            } catch (const Json::exception &) {
                // An invalid payload has no input side effects.
            }
        }
        std::lock_guard lock(inputMutex_);
        input_.Revoke();
        controller_ = false;
    }

    void Stream(Socket &ws)
    {
        if (viewers_.fetch_add(1) >= 2) {
            --viewers_;
            ws.close(httplib::ws::CloseStatus::PolicyViolation, "Too many viewers");
            return;
        }
        // A small nonblocking receive window consumes close/ping and optional frame requests.
        ws.set_read_timeout(1ms);
        uint32_t seq = 0;
        std::string message;
        while (running_ && phase_ != ENDED && ws.is_open()) {
            if (ws.read(message) == httplib::ws::ReadResult::Fail) break;
            auto frame = WaitFrame(seq);
            if (!frame) continue;
            if (!ws.send(frame->packet.data(), frame->packet.size())) break;
            seq = frame->seq;
        }
        --viewers_;
    }

    void StreamHttp(Response &res)
    {
        if (viewers_.fetch_add(1) >= 2) {
            --viewers_;
            res.status = 429;
            return;
        }
        res.set_header("X-Accel-Buffering", "no");
        res.set_chunked_content_provider("application/octet-stream",
            [this, seq = uint32_t{0}](size_t, httplib::DataSink &sink) mutable {
                auto frame = WaitFrame(seq);
                if (!running_ || phase_ == ENDED) { sink.done(); return true; }
                if (!frame) return sink.is_writable();
                seq = frame->seq;
                return sink.write(frame->packet.data(), frame->packet.size());
            }, [this](bool) { --viewers_; });
    }

    void ConfigureHttp()
    {
        using H = httplib::Server::HandlerResponse;
        server_->new_task_queue = []() { return new httplib::ThreadPool(8, 8, 16); };
        server_->set_read_timeout(1, 0).set_write_timeout(1, 0).set_keep_alive_timeout(1)
            .set_payload_max_length(8192).set_websocket_max_message_length(8192);
        server_->set_default_headers({{"Cache-Control", "no-store"}, {"Referrer-Policy", "no-referrer"},
            {"X-Content-Type-Options", "nosniff"}});
        server_->set_pre_routing_handler([this](const Request &req, Response &res) {
            if (!running_ || !SameLan(req)) { res.status = 403; return H::Handled; }
            if (req.path == "/api/health" || req.path == "/nn/api/health") return H::Unhandled;
            if (req.path.compare(0, 5, "/api/") == 0 || req.path.compare(0, 4, "/ws/") == 0 ||
                req.path.compare(0, 8, "/nn/api/") == 0 || req.path.compare(0, 7, "/nn/ws-") == 0) {
                if (!Authenticated(req)) { res.status = 401; return H::Handled; }
            }
            return H::Unhandled;
        });
        server_->Get(R"(/(nn/?|index\.html)?)", [](const Request &, Response &res) {
            res.set_content(nn::web::index, "text/html; charset=utf-8");
        });
        server_->Get("/assets/kaihong-viewer.js", [](const Request &, Response &res) {
            res.set_content(nn::web::viewer, "text/javascript; charset=utf-8");
        });
        server_->Get(R"(/(nn/)?api/health)", [this](const Request &, Response &res) {
            Reply(res, {{"ok", true}, {"service", "nn-host-agent"}, {"hostname", "开鸿"},
                {"video_ready", phase_ == LIVE && hasFrame_}});
        });
        server_->Get(R"(/(nn/)?api/info)", [this](const Request &, Response &res) { Reply(res, Info()); });
        server_->Get(R"(/(nn/)?api/preview\.jpg)", [this](const Request &, Response &res) {
            auto frame = CurrentFrame();
            if (!frame) { res.status = 503; return; }
            res.set_content(frame->packet.data() + HEADER, frame->packet.size() - HEADER, "image/jpeg");
        });
        server_->Get(R"(/(nn/)?api/stream\.bin)", [this](const Request &, Response &res) { StreamHttp(res); });
        server_->Post(R"(/(nn/)?api/p2p/offer)", [](const Request &, Response &res) {
            res.status = 501;
            Reply(res, {{"ok", false}, {"detail", "P2P is not available on this host"}});
        });
        server_->WebSocket(R"(/(ws/|nn/ws-)control)", [this](const Request &req, Socket &ws) {
            if (SameLan(req) && Authenticated(req)) Control(ws);
        });
        server_->WebSocket(R"(/(ws/|nn/ws-)stream)", [this](const Request &req, Socket &ws) {
            if (SameLan(req) && Authenticated(req)) Stream(ws);
        });
    }

    std::unique_ptr<httplib::Server> server_;
    std::thread serving_, encoding_;
    std::vector<Lan> networks_;
    std::string token_;
    std::atomic<int> width_{0}, height_{0}, captureWidth_{0};
    std::atomic<bool> running_{false}, controller_{false}, hasFrame_{false};
    std::atomic<int> phase_{0}, error_{0}, frameError_{0}, frameStage_{0}, viewers_{0};
    std::mutex rawMutex_, frameMutex_, inputMutex_;
    Clock::time_point lastEncode_{};
    uint32_t seq_ = 0;
    std::condition_variable frameChanged_, rawChanged_;
    std::shared_ptr<const Frame> frame_;
    RgbaFrame pending_;
    bool rawReady_ = false;
    nn::ShareVnc vnc_;
    nn::ShareInput input_{vnc_};
};

napi_value JsNumber(napi_env env, int value)
{
    napi_value result;
    napi_create_int32(env, value, &result);
    return result;
}

napi_value JsJson(napi_env env, const Json &value)
{
    napi_value result;
    const auto text = value.dump();
    napi_create_string_utf8(env, text.c_str(), text.size(), &result);
    return result;
}

Share *GetShare(napi_env env, napi_callback_info info)
{
    void *state = nullptr;
    napi_get_cb_info(env, info, nullptr, nullptr, nullptr, &state);
    return static_cast<Share *>(state);
}

napi_value StartShare(napi_env env, napi_callback_info info)
{
    napi_value args[1];
    size_t count = 1;
    void *data = nullptr;
    napi_get_cb_info(env, info, &count, args, nullptr, &data);
    auto &share = *static_cast<Share *>(data);
    std::array<char, 9> password{};
    size_t size = 0;
    if (count != 1 || napi_get_value_string_utf8(env, args[0], nullptr, 0, &size) != napi_ok || size > 8 ||
        napi_get_value_string_utf8(env, args[0], password.data(), password.size(), &size) != napi_ok ||
        std::find(password.begin(), password.begin() + size, '\0') != password.begin() + size) {
        return JsJson(env, share.StartResult(-1));
    }
    const auto code = share.Start(std::string(password.data(), size));
    std::fill(password.begin(), password.end(), '\0');
    return JsJson(env, share.StartResult(code));
}
}

void RegisterShare(napi_env env, napi_value exports)
{
    auto share = std::make_unique<Share>();
    if (napi_add_env_cleanup_hook(env, [](void *data) { delete static_cast<Share *>(data); }, share.get()) != napi_ok) return;
    auto *state = share.release();
    napi_property_descriptor methods[] = {
        {"shareStart", nullptr, StartShare, nullptr, nullptr, nullptr, napi_default, state},
        {"shareStatus", nullptr, [](napi_env e, napi_callback_info i) {
            return JsJson(e, GetShare(e, i)->Status());
        }, nullptr, nullptr, nullptr, napi_default, state},
        {"shareAllowInput", nullptr, [](napi_env e, napi_callback_info i) {
            return JsNumber(e, GetShare(e, i)->AllowInput());
        }, nullptr, nullptr, nullptr, napi_default, state},
        {"shareRevokeInput", nullptr, [](napi_env e, napi_callback_info i) {
            GetShare(e, i)->RevokeInput();
            return JsNumber(e, 0);
        }, nullptr, nullptr, nullptr, napi_default, state},
        {"shareStop", nullptr, [](napi_env e, napi_callback_info i) {
            GetShare(e, i)->Stop();
            return JsNumber(e, 0);
        }, nullptr, nullptr, nullptr, napi_default, state}
    };
    napi_define_properties(env, exports, sizeof(methods) / sizeof(methods[0]), methods);
}
