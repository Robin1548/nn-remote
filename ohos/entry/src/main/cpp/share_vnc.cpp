#include "share_vnc.h"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <utility>
#include <rfb/rfbclient.h>

namespace nn {
namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
char clientTag;
constexpr size_t MAX_INPUT_EVENTS = 1024;
}

ShareVnc::~ShareVnc() { Stop(); }

void ShareVnc::Start(std::string password, Pixels pixels, Ended ended)
{
    Stop();
    password_ = std::move(password);
    running_ = true;
    worker_ = std::thread([this, pixels = std::move(pixels), ended = std::move(ended)]() {
        const auto code = Run(pixels);
        if (running_.exchange(false)) ended(code);
    });
}

void ShareVnc::Stop()
{
    running_ = false;
    if (worker_.joinable()) worker_.join();
    std::lock_guard lock(queueMutex_);
    queue_.clear();
    release_ = false;
    pressed_.clear();
    x_ = y_ = mask_ = width_ = height_ = geometryError_ = 0;
    changed_ = false;
    std::fill(password_.begin(), password_.end(), '\0');
    password_.clear();
    std::vector<uint8_t>().swap(pixels_);
}

bool ShareVnc::Key(uint32_t key, bool down) { return Enqueue({key, down, 0, 0, 0, false}); }
bool ShareVnc::Pointer(int x, int y, int mask, bool motion) { return Enqueue({0, false, x, y, mask, motion}); }

bool ShareVnc::Enqueue(Event event)
{
    std::lock_guard lock(queueMutex_);
    if (!running_) return false;
    if (event.motion && !queue_.empty() && queue_.back().motion && event.mask == queue_.back().mask) {
        queue_.back() = event;
        return true;
    }
    if (queue_.size() >= MAX_INPUT_EVENTS) {
        queue_.clear();
        release_ = true;
        return false;
    }
    queue_.push_back(event);
    return true;
}

void ShareVnc::ReleaseInput()
{
    std::lock_guard lock(queueMutex_);
    queue_.clear();
    release_ = true;
}

bool ShareVnc::ReleaseSent(rfbClient *client)
{
    bool ok = true;
    for (const auto key : pressed_) ok = SendKeyEvent(client, key, FALSE) && ok;
    pressed_.clear();
    if (mask_) ok = SendPointerEvent(client, x_, y_, 0) && ok;
    mask_ = 0;
    return ok;
}

bool ShareVnc::Flush(rfbClient *client)
{
    for (int i = 0; i < 128 && running_; ++i) {
        Event event{};
        bool release;
        {
            std::lock_guard lock(queueMutex_);
            release = std::exchange(release_, false);
            if (!release) {
                if (queue_.empty()) return true;
                event = queue_.front();
                queue_.pop_front();
            }
        }
        if (release) {
            if (!ReleaseSent(client)) return false;
        } else if (event.key) {
            if (!SendKeyEvent(client, event.key, event.down)) return false;
            if (event.down) pressed_.insert(event.key);
            else pressed_.erase(event.key);
        } else {
            if (!SendPointerEvent(client, event.x, event.y, event.mask)) return false;
            x_ = event.x;
            y_ = event.y;
            mask_ = event.mask;
        }
    }
    return true;
}

ShareVnc &ShareVnc::Of(rfbClient *client)
{
    return *static_cast<ShareVnc *>(rfbClientGetClientData(client, &clientTag));
}

int8_t ShareVnc::Allocate(rfbClient *client)
{
    auto &self = Of(client);
    const auto w = client->width;
    const auto h = client->height;
    if (w < 1 || h < 1 || w > 4096 || h > 4096 || (self.width_ && (self.width_ != w || self.height_ != h))) {
        self.geometryError_ = DISPLAY_CHANGED;
        return FALSE;
    }
    self.width_ = w;
    self.height_ = h;
    self.pixels_.assign(static_cast<size_t>(w) * h * 4, 0);
    client->frameBuffer = self.pixels_.data();
    return TRUE;
}

char *ShareVnc::Password(rfbClient *client)
{
    return strdup(Of(client).password_.c_str());
}

int ShareVnc::Run(const Pixels &pixels)
{
    auto *candidate = rfbGetClient(8, 3, 4); // RGBX on the supported little-endian ABIs.
    if (!candidate) return CONNECT_FAILED;
    free(candidate->serverHost);
    candidate->serverHost = strdup("127.0.0.1");
    if (!candidate->serverHost) {
        rfbClientCleanup(candidate);
        return CONNECT_FAILED;
    }
    candidate->serverPort = 5900;
    candidate->connectTimeout = 2;
    candidate->readTimeout = 2;
    candidate->appData.shareDesktop = TRUE;
    candidate->appData.encodingsString = "copyrect zrle zlib hextile raw";
    candidate->canHandleNewFBSize = TRUE;
    candidate->MallocFrameBuffer = Allocate;
    candidate->GotFrameBufferUpdate = [](rfbClient *client, int, int, int w, int h) {
        if (w > 0 && h > 0) Of(client).changed_ = true;
    };
    candidate->GetPassword = Password;
    rfbClientSetClientData(candidate, &clientTag, this);
    const uint32_t auth = password_.empty() ? rfbNoAuth : rfbVncAuth;
    SetClientAuthSchemes(candidate, &auth, 1);
    const bool connected = rfbInitClient(candidate, nullptr, nullptr); // Frees candidate on failure.
    std::fill(password_.begin(), password_.end(), '\0');
    password_.clear();
    if (!connected) return geometryError_ ? geometryError_ : CONNECT_FAILED;
    const std::unique_ptr<rfbClient, decltype(&rfbClientCleanup)> client(candidate, rfbClientCleanup);
    const auto deadline = Clock::now() + 5s;
    bool received = false;
    while (running_) {
        if (!Flush(client.get())) break;
        if (changed_ && pixels(pixels_.data(), width_, height_)) {
            changed_ = false;
            received = true;
        }
        if (!received && Clock::now() >= deadline) return NO_FIRST_FRAME;
        const auto events = WaitForMessage(client.get(), 5000);
        if (events < 0 || (events > 0 && !HandleRFBServerMessage(client.get()))) break;
    }
    ReleaseSent(client.get());
    return geometryError_ ? geometryError_ : CONNECTION_LOST;
}
}
