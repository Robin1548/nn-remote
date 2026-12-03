#include "share.h"
#include <multimedia/player_framework/native_avbuffer.h>
#include <multimedia/player_framework/native_avcapability.h>
#include <multimedia/player_framework/native_avcodec_videodecoder.h>
#include <multimedia/player_framework/native_avformat.h>
#include <napi/native_api.h>
#include <native_window/external_window.h>

#include <atomic>
#include <charconv>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <utility>

namespace {
class Decoder final {
public:
    ~Decoder()
    {
        closing_.store(true);
        if (codec_) {
            if (started_) {
                OH_VideoDecoder_Stop(codec_);
            }
            // Stop/Destroy drain codec callbacks before the user-data and window are released.
            OH_VideoDecoder_Destroy(codec_);
        }
        if (window_) {
            OH_NativeWindow_DestroyNativeWindow(window_);
        }
    }

    bool Start(uint64_t surface, int width, int height, bool hardware)
    {
        if (OH_NativeWindow_CreateNativeWindowFromSurfaceId(surface, &window_) != 0 || !window_) {
            return false;
        }
        auto *cap = OH_AVCodec_GetCapabilityByCategory(OH_AVCODEC_MIMETYPE_VIDEO_AVC, false,
            hardware ? HARDWARE : SOFTWARE);
        if (cap) {
            codec_ = OH_VideoDecoder_CreateByName(OH_AVCapability_GetName(cap));
        }
        if (!codec_) {
            return false;
        }
        OH_AVCodecCallback cb = {OnError, OnStreamChanged, OnInput, OnOutput};
        auto *format = OH_AVFormat_Create();
        if (!format) {
            return false;
        }
        OH_AVFormat_SetIntValue(format, OH_MD_KEY_WIDTH, width);
        OH_AVFormat_SetIntValue(format, OH_MD_KEY_HEIGHT, height);
        OH_AVFormat_SetIntValue(format, OH_MD_KEY_VIDEO_ENABLE_LOW_LATENCY, 1);
        // Surface scaling is handled by XComponent. The codec owns the output buffers.
        const bool configured = OH_VideoDecoder_RegisterCallback(codec_, cb, this) == AV_ERR_OK &&
            OH_VideoDecoder_Configure(codec_, format) == AV_ERR_OK &&
            OH_VideoDecoder_SetSurface(codec_, window_) == AV_ERR_OK &&
            OH_VideoDecoder_Prepare(codec_) == AV_ERR_OK;
        OH_AVFormat_Destroy(format);
        started_ = configured && OH_VideoDecoder_Start(codec_) == AV_ERR_OK;
        return started_;
    }

    int Submit(const uint8_t *data, int size, bool idr, int64_t pts)
    {
        if (failed_.load()) {
            return -1;
        }
        std::pair<uint32_t, OH_AVBuffer *> slot;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (inputs_.empty()) {
                return 0;
            }
            slot = inputs_.front();
            inputs_.pop_front();
        }
        auto *address = OH_AVBuffer_GetAddr(slot.second);
        if (address && size <= OH_AVBuffer_GetCapacity(slot.second)) {
            std::memcpy(address, data, static_cast<size_t>(size));
            OH_AVCodecBufferAttr attr{pts, size, 0, idr ? AVCODEC_BUFFER_FLAGS_SYNC_FRAME : AVCODEC_BUFFER_FLAGS_NONE};
            if (OH_AVBuffer_SetBufferAttr(slot.second, &attr) == AV_ERR_OK &&
                OH_VideoDecoder_PushInputBuffer(codec_, slot.first) == AV_ERR_OK) {
                return 1;
            }
        }
        failed_.store(true);
        return -1;
    }

    int Rendered() const { return failed_.load() ? -1 : rendered_.load(); }

private:
    static void OnError(OH_AVCodec *, int32_t, void *opaque)
    {
        static_cast<Decoder *>(opaque)->failed_.store(true);
    }
    static void OnStreamChanged(OH_AVCodec *, OH_AVFormat *, void *) {}
    static void OnInput(OH_AVCodec *, uint32_t index, OH_AVBuffer *buffer, void *opaque)
    {
        auto &self = *static_cast<Decoder *>(opaque);
        std::lock_guard<std::mutex> lock(self.mutex_);
        if (!self.closing_.load() && buffer) {
            self.inputs_.emplace_back(index, buffer);
        }
    }
    static void OnOutput(OH_AVCodec *codec, uint32_t index, OH_AVBuffer *buffer, void *opaque)
    {
        auto &self = *static_cast<Decoder *>(opaque);
        if (self.closing_.load()) {
            return;
        }
        OH_AVCodecBufferAttr attr{};
        if (buffer && OH_AVBuffer_GetBufferAttr(buffer, &attr) == AV_ERR_OK &&
            (attr.flags & (AVCODEC_BUFFER_FLAGS_CODEC_DATA | AVCODEC_BUFFER_FLAGS_EOS)) != 0) {
            OH_VideoDecoder_FreeOutputBuffer(codec, index);
            return;
        }
        if (OH_VideoDecoder_RenderOutputBuffer(codec, index) == AV_ERR_OK) {
            self.rendered_.fetch_add(1);
        } else {
            self.failed_.store(true);
        }
    }

    OH_AVCodec *codec_ = nullptr;
    OHNativeWindow *window_ = nullptr;
    bool started_ = false;
    std::atomic_bool closing_{false};
    std::atomic_bool failed_{false};
    std::atomic_int rendered_{0};
    std::mutex mutex_;
    std::deque<std::pair<uint32_t, OH_AVBuffer *>> inputs_;
};

struct State {
    std::unique_ptr<Decoder> decoder;
};

napi_value Bool(napi_env env, bool value)
{
    napi_value out;
    napi_get_boolean(env, value, &out);
    return out;
}

napi_value Number(napi_env env, int value)
{
    napi_value out;
    napi_create_int32(env, value, &out);
    return out;
}

napi_value Start(napi_env env, napi_callback_info info)
{
    size_t argc = 3;
    napi_value args[3];
    void *data = nullptr;
    char surface[24]{};
    size_t length = 0;
    uint64_t surfaceId = 0;
    int32_t w = 0, h = 0;
    if (napi_get_cb_info(env, info, &argc, args, nullptr, &data) != napi_ok || argc != 3 ||
        napi_get_value_string_utf8(env, args[0], surface, sizeof(surface), &length) != napi_ok ||
        napi_get_value_int32(env, args[1], &w) != napi_ok || napi_get_value_int32(env, args[2], &h) != napi_ok ||
        w <= 0 || w > 4096 || h <= 0 || h > 4096) {
        return Bool(env, false);
    }
    const auto parsed = std::from_chars(surface, surface + length, surfaceId);
    if (parsed.ec != std::errc{} || parsed.ptr != surface + length || surfaceId == 0) {
        return Bool(env, false);
    }
    auto &decoder = static_cast<State *>(data)->decoder;
    decoder.reset();
    for (bool hardware : {true, false}) {
        auto next = std::make_unique<Decoder>();
        if (next->Start(surfaceId, w, h, hardware)) {
            decoder = std::move(next);
            return Bool(env, true);
        }
    }
    return Bool(env, false);
}

napi_value Submit(napi_env env, napi_callback_info info)
{
    size_t argc = 5;
    napi_value args[5];
    void *data = nullptr, *bytes = nullptr;
    size_t length = 0;
    uint32_t offset = 0, size = 0;
    int64_t pts = 0;
    bool idr = false;
    if (napi_get_cb_info(env, info, &argc, args, nullptr, &data) != napi_ok || argc != 5 ||
        napi_get_arraybuffer_info(env, args[0], &bytes, &length) != napi_ok ||
        napi_get_value_uint32(env, args[1], &offset) != napi_ok || napi_get_value_uint32(env, args[2], &size) != napi_ok ||
        napi_get_value_bool(env, args[3], &idr) != napi_ok || napi_get_value_int64(env, args[4], &pts) != napi_ok ||
        !bytes || offset > length || size == 0 || size > length - offset || size > 16 * 1024 * 1024) {
        return Number(env, -1);
    }
    auto &decoder = static_cast<State *>(data)->decoder;
    return Number(env, decoder ? decoder->Submit(static_cast<uint8_t *>(bytes) + offset,
        static_cast<int>(size), idr, pts) : -1);
}

napi_value Rendered(napi_env env, napi_callback_info info)
{
    void *data = nullptr;
    napi_get_cb_info(env, info, nullptr, nullptr, nullptr, &data);
    const auto &decoder = static_cast<State *>(data)->decoder;
    return Number(env, decoder ? decoder->Rendered() : 0);
}

napi_value Stop(napi_env env, napi_callback_info info)
{
    void *data = nullptr;
    napi_get_cb_info(env, info, nullptr, nullptr, nullptr, &data);
    static_cast<State *>(data)->decoder.reset();
    napi_value out;
    napi_get_undefined(env, &out);
    return out;
}

napi_value Init(napi_env env, napi_value exports)
{
    auto state = std::make_unique<State>();
    if (napi_add_env_cleanup_hook(env, [](void *data) { delete static_cast<State *>(data); }, state.get()) != napi_ok) {
        return nullptr;
    }
    auto *data = state.release();
    napi_property_descriptor props[] = {
        {"start", nullptr, Start, nullptr, nullptr, nullptr, napi_default, data},
        {"submit", nullptr, Submit, nullptr, nullptr, nullptr, napi_default, data},
        {"rendered", nullptr, Rendered, nullptr, nullptr, nullptr, napi_default, data},
        {"stop", nullptr, Stop, nullptr, nullptr, nullptr, napi_default, data},
    };
    napi_define_properties(env, exports, sizeof(props) / sizeof(props[0]), props);
    RegisterShare(env, exports);
    return exports;
}

napi_module module = {1, 0, nullptr, Init, "nn_decoder", nullptr, {nullptr}};
} // namespace

extern "C" __attribute__((constructor)) void RegisterNnDecoder()
{
    napi_module_register(&module);
}
