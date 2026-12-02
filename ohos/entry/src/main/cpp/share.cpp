#include "share.h"
#include "share_input.h"
#include "web_assets.h"

#include <arpa/inet.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <native_buffer/native_buffer.h>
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
#include <vector>
#include <multimedia/image_framework/image/image_packer_native.h>
#include <multimedia/image_framework/image/pixelmap_native.h>
#include <multimedia/player_framework/native_avbuffer.h>
#include <multimedia/player_framework/native_avscreen_capture.h>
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

class Share {
public:
    ~Share() { Stop(); }

    int Start(int displayWidth, int displayHeight)
    {
        Stop();
        if (displayWidth < 64 || displayHeight < 64 || displayWidth > 16384 || displayHeight > 16384) return -1;
        networks_ = LocalNetworks();
        if (networks_.empty()) return -2;
        token_ = NewToken();
        if (token_.empty()) return -3;
        width_ = displayWidth;
        height_ = displayHeight;
        double scale = std::min(1.0, 1024.0 / std::max(width_, height_));
        captureWidth_ = std::max(2, static_cast<int>(width_ * scale) & ~1);
        captureHeight_ = std::max(2, static_cast<int>(height_ * scale) & ~1);
        server_ = std::make_unique<httplib::Server>();
        ConfigureHttp();
        if (!server_->bind_to_port("0.0.0.0", PORT)) {
            Stop();
            return -4;
        }
        error_ = 0;
        frameError_ = 0;
        captureVisible_ = true;
        fullScreen_ = true;
        phase_ = STARTING;
        running_ = true;
        serving_ = std::thread([this]() {
            server_->listen_after_bind();
            if (running_) CaptureEnded(-5);
        });
        capture_ = OH_AVScreenCapture_Create();
        if (!capture_) { Stop(); return -6; }
        auto code = OH_AVScreenCapture_SetStateCallback(capture_, OnState, this);
        if (code == AV_SCREEN_CAPTURE_ERR_OK) code = OH_AVScreenCapture_SetErrorCallback(capture_, OnError, this);
        if (code == AV_SCREEN_CAPTURE_ERR_OK) code = OH_AVScreenCapture_SetDataCallback(capture_, OnData, this);
        if (code == AV_SCREEN_CAPTURE_ERR_OK) {
            code = OH_AVScreenCapture_SetCaptureContentChangedCallback(capture_, OnContent, this);
        }
        OH_AVScreenCaptureConfig config{};
        config.captureMode = OH_CAPTURE_HOME_SCREEN;
        config.dataType = OH_ORIGINAL_STREAM;
        config.videoInfo.videoCapInfo.videoFrameWidth = captureWidth_;
        config.videoInfo.videoCapInfo.videoFrameHeight = captureHeight_;
        config.videoInfo.videoCapInfo.videoSource = OH_VIDEO_SOURCE_SURFACE_RGBA;
        if (code == AV_SCREEN_CAPTURE_ERR_OK) code = OH_AVScreenCapture_Init(capture_, config);
        if (code == AV_SCREEN_CAPTURE_ERR_OK) code = OH_AVScreenCapture_SetMicrophoneEnabled(capture_, false);
        if (code == AV_SCREEN_CAPTURE_ERR_OK) {
            OH_AVScreenCapture_SetMaxVideoFrameRate(capture_, FPS);
            // Clients render the local pointer. Avoid baking a second cursor into the video.
            OH_AVScreenCapture_ShowCursor(capture_, false);
            code = OH_AVScreenCapture_StartScreenCapture(capture_);
        }
        if (code != AV_SCREEN_CAPTURE_ERR_OK) Stop();
        return code;
    }

    void Stop()
    {
        running_ = false;
        phase_ = 0;
        ForgetFrame();
        {
            std::lock_guard lock(inputMutex_);
            input_.Revoke();
        }
        if (server_) server_->stop();
        if (capture_) {
            OH_AVScreenCapture_StopScreenCapture(capture_);
            OH_AVScreenCapture_Release(capture_);
            capture_ = nullptr;
        }
        if (serving_.joinable()) serving_.join();
        server_.reset();
        token_.clear();
        networks_.clear();
        lastEncode_ = {};
        seq_ = 0;
        error_ = 0;
        frameError_ = 0;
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
            {"fullScreen", fullScreen_.load() && captureVisible_.load()}};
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
        return running_ && controller_ && phase_ == LIVE && captureVisible_ && fullScreen_ && hasFrame_;
    }

    std::shared_ptr<const Frame> CurrentFrame()
    {
        std::lock_guard lock(frameMutex_);
        return phase_ == LIVE && captureVisible_ ? frame_ : nullptr;
    }

    std::shared_ptr<const Frame> WaitFrame(uint32_t seq)
    {
        std::unique_lock lock(frameMutex_);
        frameChanged_.wait_for(lock, 200ms, [&]() {
            return !running_ || phase_ == ENDED || (frame_ && frame_->seq != seq);
        });
        if (!running_ || phase_ != LIVE || !captureVisible_ || !frame_ || frame_->seq == seq) return nullptr;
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
        phase_ = ENDED;
        ForgetFrame();
    }

    static void OnState(OH_AVScreenCapture *, OH_AVScreenCaptureStateCode state, void *data)
    {
        auto &self = *static_cast<Share *>(data);
        if (!self.running_) return;
        switch (state) {
            case OH_SCREEN_CAPTURE_STATE_STARTED: {
                int expected = STARTING;
                self.phase_.compare_exchange_strong(expected, LIVE);
                break;
            }
            case OH_SCREEN_CAPTURE_STATE_ENTER_PRIVATE_SCENE:
                self.captureVisible_ = false;
                self.ForgetFrame();
                break;
            case OH_SCREEN_CAPTURE_STATE_EXIT_PRIVATE_SCENE:
                self.captureVisible_ = true;
                break;
            case OH_SCREEN_CAPTURE_STATE_CANCELED:
            case OH_SCREEN_CAPTURE_STATE_STOPPED_BY_USER:
            case OH_SCREEN_CAPTURE_STATE_INTERRUPTED_BY_OTHER:
            case OH_SCREEN_CAPTURE_STATE_STOPPED_BY_CALL:
            case OH_SCREEN_CAPTURE_STATE_STOPPED_BY_USER_SWITCHES:
                self.CaptureEnded(100 + state);
                break;
            default:
                break;
        }
    }

    static void OnError(OH_AVScreenCapture *, int32_t error, void *data)
    {
        static_cast<Share *>(data)->CaptureEnded(error);
    }

    static void OnContent(OH_AVScreenCapture *, OH_AVScreenCaptureContentChangedEvent event,
        OH_Rect *area, void *data)
    {
        auto &self = *static_cast<Share *>(data);
        if (!self.running_) return;
        if (event == OH_SCREEN_CAPTURE_CONTENT_UNAVAILABLE) {
            self.CaptureEnded(110);
            return;
        }
        self.captureVisible_ = event == OH_SCREEN_CAPTURE_CONTENT_VISIBLE;
        if (area && area->width && area->height) {
            // An app/window or a cropped capture doesn't map to full-display input coordinates.
            self.fullScreen_ = (area->x == 0 && area->y == 0 &&
                ((area->width == self.width_ && area->height == self.height_) ||
                 (area->width == self.captureWidth_ && area->height == self.captureHeight_)));
        }
        if (!self.captureVisible_) self.ForgetFrame();
    }

    static void OnData(OH_AVScreenCapture *, OH_AVBuffer *buffer, OH_AVScreenCaptureBufferType type,
        int64_t, void *data)
    {
        if (type != OH_SCREEN_CAPTURE_BUFFERTYPE_VIDEO || !buffer) return;
        static_cast<Share *>(data)->Encode(buffer);
    }

    void Encode(OH_AVBuffer *buffer)
    {
        if (phase_ != LIVE || !captureVisible_) return;
        std::unique_lock lock(encodeMutex_, std::try_to_lock);
        if (!lock.owns_lock()) return;
        const auto now = Clock::now();
        if (now - lastEncode_ < (viewers_ > 0 ? 1000ms / FPS : 450ms)) return;
        lastEncode_ = now;
        auto *native = OH_AVBuffer_GetNativeBuffer(buffer);
        OH_PixelmapNative *image = nullptr;
        if (!native) { frameError_ = -1; return; }
        const std::unique_ptr<OH_NativeBuffer, decltype(&OH_NativeBuffer_Unreference)> source(native,
            OH_NativeBuffer_Unreference);
        auto code = OH_PixelmapNative_CreatePixelmapFromNativeBuffer(source.get(), &image);
        if (code != IMAGE_SUCCESS || !image) { frameError_ = code ? code : -2; return; }
        const std::unique_ptr<OH_PixelmapNative, decltype(&OH_PixelmapNative_Release)> map(image,
            OH_PixelmapNative_Release);
        OH_Pixelmap_ImageInfo *imageInfo = nullptr;
        OH_PixelmapImageInfo_Create(&imageInfo);
        if (!imageInfo) { frameError_ = -3; return; }
        const std::unique_ptr<OH_Pixelmap_ImageInfo, decltype(&OH_PixelmapImageInfo_Release)> info(imageInfo,
            OH_PixelmapImageInfo_Release);
        uint32_t width = 0, height = 0;
        OH_PixelmapNative_GetImageInfo(image, imageInfo);
        OH_PixelmapImageInfo_GetWidth(imageInfo, &width);
        OH_PixelmapImageInfo_GetHeight(imageInfo, &height);
        if (!width || !height || width > 4096 || height > 4096) { frameError_ = -4; return; }
        OH_ImagePackerNative *imagePacker = nullptr;
        OH_ImagePackerNative_Create(&imagePacker);
        const std::unique_ptr<OH_ImagePackerNative, decltype(&OH_ImagePackerNative_Release)> packer(imagePacker,
            OH_ImagePackerNative_Release);
        OH_PackingOptions *imageOptions = nullptr;
        OH_PackingOptions_Create(&imageOptions);
        const std::unique_ptr<OH_PackingOptions, decltype(&OH_PackingOptions_Release)> options(imageOptions,
            OH_PackingOptions_Release);
        if (!packer || !options) { frameError_ = -5; return; }
        char jpeg[] = "image/jpeg";
        Image_MimeType mime{jpeg, sizeof(jpeg) - 1};
        OH_PackingOptions_SetMimeType(options.get(), &mime);
        OH_PackingOptions_SetQuality(options.get(), 65);
        auto frame = std::make_shared<Frame>();
        size_t size = MAX_JPEG;
        frame->packet.resize(HEADER + size);
        code = OH_ImagePackerNative_PackToDataFromPixelmap(packer.get(), options.get(), map.get(),
            reinterpret_cast<uint8_t *>(frame->packet.data() + HEADER), &size);
        if (code != IMAGE_SUCCESS || !size || size > MAX_JPEG) { frameError_ = code ? code : -6; return; }
        frameError_ = 0;
        frame->packet.resize(HEADER + size);
        frame->packet.replace(0, 4, "NNF2", 4);
        frame->seq = ++seq_;
        Put32(frame->packet, 4, frame->seq);
        Put16(frame->packet, 8, width_);
        Put16(frame->packet, 10, height_);
        Put16(frame->packet, 12, width);
        Put16(frame->packet, 14, height);
        frame->packet[21] = 2; // Every JPEG is independently decodable, so slow viewers can skip frames.
        Put32(frame->packet, 22, static_cast<uint32_t>(size));
        {
            std::lock_guard frameLock(frameMutex_);
            if (!running_ || phase_ != LIVE || !captureVisible_) return;
            frame_ = std::move(frame);
            hasFrame_ = true;
        }
        frameChanged_.notify_all();
    }

    Json Info() const
    {
        const Json display = {{"index", 0}, {"name", "开鸿主屏"}, {"primary", true},
            {"width", width_}, {"height", height_}, {"x", 0}, {"y", 0}};
        return {{"ok", true}, {"hostname", "开鸿"}, {"platform", "openharmony"}, {"ips", Addresses()},
            {"agent_http_port", PORT}, {"sunshine_port", 0}, {"displays", Json::array({display})},
            {"p2p", {{"enabled", false}}}, {"stream", {{"fps", FPS}, {"max_width", captureWidth_},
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
                    if (!ws.send(Json{{"t", "cfg_ack"}, {"fps", FPS}, {"max_width", captureWidth_},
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
        server_->Get(R"(/(nn/)?api/health)", [](const Request &, Response &res) {
            Reply(res, {{"ok", true}, {"service", "nn-host-agent"}, {"hostname", "开鸿"}});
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

    OH_AVScreenCapture *capture_ = nullptr;
    std::unique_ptr<httplib::Server> server_;
    std::thread serving_;
    std::vector<Lan> networks_;
    std::string token_;
    int width_ = 0, height_ = 0;
    int captureWidth_ = 0, captureHeight_ = 0;
    std::atomic<bool> running_{false}, captureVisible_{false}, fullScreen_{false};
    std::atomic<bool> controller_{false}, hasFrame_{false};
    std::atomic<int> phase_{0}, error_{0}, frameError_{0}, viewers_{0};
    std::mutex encodeMutex_, frameMutex_, inputMutex_;
    Clock::time_point lastEncode_{};
    uint32_t seq_ = 0;
    std::condition_variable frameChanged_;
    std::shared_ptr<const Frame> frame_;
    nn::ShareInput input_;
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
    napi_value args[2];
    size_t count = 2;
    void *data = nullptr;
    int32_t width = 0, height = 0;
    napi_get_cb_info(env, info, &count, args, nullptr, &data);
    auto &share = *static_cast<Share *>(data);
    if (count != 2 || napi_get_value_int32(env, args[0], &width) != napi_ok ||
        napi_get_value_int32(env, args[1], &height) != napi_ok) return JsJson(env, share.StartResult(-1));
    return JsJson(env, share.StartResult(share.Start(width, height)));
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
