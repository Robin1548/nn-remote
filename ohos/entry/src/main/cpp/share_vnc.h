#pragma once

#include <atomic>
#include <cstdint>
#include <deque>
#include <functional>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <vector>

struct _rfbClient;

namespace nn {
class ShareVnc {
public:
    static constexpr int CONNECT_FAILED = -20;
    static constexpr int CONNECTION_LOST = -21;
    static constexpr int DISPLAY_CHANGED = -22;
    static constexpr int NO_FIRST_FRAME = -23;

    // The frame memory belongs to the VNC worker and is valid only during the callback.
    using Pixels = std::function<bool(const uint8_t *, int, int)>;
    using Ended = std::function<void(int)>;

    ~ShareVnc();
    void Start(std::string password, Pixels pixels, Ended ended);
    void Stop();
    bool Key(uint32_t key, bool down);
    bool Pointer(int x, int y, int mask, bool motion);
    void ReleaseInput();

private:
    struct Event {
        uint32_t key;
        bool down;
        int x;
        int y;
        int mask;
        bool motion;
    };

    static ShareVnc &Of(_rfbClient *client);
    static int8_t Allocate(_rfbClient *client);
    static char *Password(_rfbClient *client);
    bool Enqueue(Event event);
    bool Flush(_rfbClient *client);
    bool ReleaseSent(_rfbClient *client);
    int Run(const Pixels &pixels);

    std::thread worker_;
    std::atomic<bool> running_{false};
    std::mutex queueMutex_;
    std::deque<Event> queue_;
    bool release_ = false;
    std::string password_;
    std::vector<uint8_t> pixels_;
    bool changed_ = false;
    int width_ = 0, height_ = 0, geometryError_ = 0;
    std::set<uint32_t> pressed_;
    int x_ = 0, y_ = 0, mask_ = 0;
};
}
