package com.yg.nnremote.core;

import android.media.MediaCodec;
import android.media.MediaFormat;
import android.os.Build;
import android.os.Process;
import android.util.Log;
import android.view.Surface;

import org.jcodec.codecs.h264.H264Utils;
import org.jcodec.codecs.h264.io.model.SeqParameterSet;
import org.jcodec.codecs.h264.io.model.VUIParameters;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 低延迟硬件 H.264 (Annex-B) MediaCodec 解码器：
 * 1. 对每个 IDR 关键帧内的 SPS NALU 动态重写 VUI bitstream_restriction：
 *    num_ref_frames = 1, max_num_reorder_frames = 0, max_dec_frame_buffering = 1，
 *    从比特流语法层禁止高通/联发科/麒麟解码器分配 6~8 帧 DPB 重排缓冲池！
 * 2. 启用芯片厂私有的瞬时解码键：
 *    vendor.qti-ext-dec-instant-decode.enable = 1 / vendor.qti-ext-dec-low-latency.enable = 1。
 * 3. 拆分独立实时输入线程 (NN-H264In) 与独立实时输出渲染线程 (NN-H264Out)，
 *    DSP 解完瞬间 0ms 立即 releaseOutputBuffer 上屏，杜绝跨帧等待延迟。
 */
public class H264HardwareDecoder {
    private static final String TAG = "NN-H264Dec";

    public interface Callback {
        void onFrameRendered(int srcW, int srcH, int frameW, int frameH, String cursorShape);
        void onNeedKeyframe();
    }

    private static final class EncodedFrame {
        final byte[] data;
        final int offset;
        final int length;
        final int origW;
        final int origH;
        final int frameW;
        final int frameH;
        final boolean isKeyframe;
        final String cursorShape;

        EncodedFrame(byte[] data, int offset, int length,
                     int origW, int origH, int frameW, int frameH,
                     boolean isKeyframe, String cursorShape) {
            this.data = data;
            this.offset = offset;
            this.length = length;
            this.origW = origW;
            this.origH = origH;
            this.frameW = frameW;
            this.frameH = frameH;
            this.isKeyframe = isKeyframe;
            this.cursorShape = cursorShape;
        }
    }

    private static final class FrameMeta {
        final long submitNs;
        final int origW;
        final int origH;
        final int frameW;
        final int frameH;
        final String cursorShape;

        FrameMeta(long submitNs, int origW, int origH, int frameW, int frameH, String cursorShape) {
            this.submitNs = submitNs;
            this.origW = origW;
            this.origH = origH;
            this.frameW = frameW;
            this.frameH = frameH;
            this.cursorShape = cursorShape;
        }
    }

    private final AtomicBoolean running = new AtomicBoolean(false);
    private final BlockingQueue<EncodedFrame> queue = new LinkedBlockingQueue<>();
    private final ConcurrentHashMap<Long, FrameMeta> ptsMetaMap = new ConcurrentHashMap<>();
    private final Object surfaceLock = new Object();
    private final Object codecLock = new Object();

    private volatile Surface outputSurface = null;
    private volatile boolean surfaceChanged = false;
    private volatile Callback callback = null;

    private volatile MediaCodec codec = null;
    private volatile int configuredW = 0;
    private volatile int configuredH = 0;
    /** 曾经遇到过的超大帧所需的输入缓冲区大小；重建解码器时按它放大 KEY_MAX_INPUT_SIZE。 */
    private volatile int minInputSize = 0;
    private volatile boolean awaitingIdr = true;
    private long ptsUs = 0L;
    private long lastNeedKfMs = 0L;
    private volatile float lastDecodeMs = 0f;
    private volatile FrameMeta fallbackMeta = new FrameMeta(0L, 2560, 1440, 1920, 1080, "arrow");

    private Thread inputThread = null;
    private Thread outputThread = null;

    public float getLastDecodeMs() {
        return lastDecodeMs;
    }

    public synchronized void start(Callback cb) {
        this.callback = cb;
        if (running.getAndSet(true)) return;
        queue.clear();
        ptsMetaMap.clear();
        awaitingIdr = true;

        inputThread = new Thread(this::inputLoop, "NN-H264In");
        inputThread.setPriority(Thread.MAX_PRIORITY);
        outputThread = new Thread(this::outputLoop, "NN-H264Out");
        outputThread.setPriority(Thread.MAX_PRIORITY);
        inputThread.start();
        outputThread.start();
    }

    public synchronized void stop() {
        running.set(false);
        queue.clear();
        ptsMetaMap.clear();
        Thread ti = inputThread;
        Thread to = outputThread;
        inputThread = null;
        outputThread = null;
        if (ti != null) ti.interrupt();
        if (to != null) to.interrupt();
        releaseCodecQuiet();
    }

    public void attachSurface(Surface surface) {
        synchronized (surfaceLock) {
            if (outputSurface == surface && surface != null && surface.isValid()) return;
            outputSurface = surface;
            surfaceChanged = true;
            awaitingIdr = true;
        }
        queue.clear();
        requestKeyframeThrottled();
    }

    public void detachSurface() {
        synchronized (surfaceLock) {
            outputSurface = null;
            surfaceChanged = true;
            awaitingIdr = true;
        }
        queue.clear();
    }

    public boolean hasValidSurface() {
        Surface s = outputSurface;
        return s != null && s.isValid();
    }

    public void submitFrame(byte[] data, int off, int len,
                            int origW, int origH, int frameW, int frameH,
                            boolean isKeyframe, String cursorShape) {
        if (!running.get() || data == null || len <= 4) return;
        if (!hasValidSurface()) return;

        if (isKeyframe) {
            queue.clear();
        } else if (queue.size() >= 6) {
            // Never accumulate input backlog; request clean IDR if decoder stalled
            queue.clear();
            awaitingIdr = true;
            requestKeyframeThrottled();
            return;
        }
        queue.offer(new EncodedFrame(data, off, len, origW, origH, frameW, frameH, isKeyframe, cursorShape));
    }

    private void requestKeyframeThrottled() {
        long now = System.currentTimeMillis();
        if (now - lastNeedKfMs < 600L) return;
        lastNeedKfMs = now;
        Callback cb = callback;
        if (cb != null) cb.onNeedKeyframe();
    }

    private void inputLoop() {
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_DISPLAY);
        } catch (Throwable ignored) {}

        while (running.get()) {
            try {
                if (surfaceChanged) {
                    synchronized (surfaceLock) {
                        surfaceChanged = false;
                    }
                    releaseCodecQuiet();
                    awaitingIdr = true;
                }

                EncodedFrame f = queue.poll(60, TimeUnit.MILLISECONDS);
                if (f == null || !running.get()) continue;

                Surface surf;
                synchronized (surfaceLock) {
                    surf = outputSurface;
                }
                if (surf == null || !surf.isValid()) {
                    releaseCodecQuiet();
                    awaitingIdr = true;
                    continue;
                }

                MediaCodec mc = codec;
                boolean dimsChanged = (f.frameW != configuredW || f.frameH != configuredH);
                if (mc == null || dimsChanged) {
                    if (!f.isKeyframe) {
                        awaitingIdr = true;
                        requestKeyframeThrottled();
                        continue;
                    }
                    if (!configureCodec(surf, f.frameW, f.frameH)) {
                        awaitingIdr = true;
                        requestKeyframeThrottled();
                        Thread.sleep(100);
                        continue;
                    }
                    mc = codec;
                    awaitingIdr = false;
                } else if (awaitingIdr) {
                    if (!f.isKeyframe) {
                        requestKeyframeThrottled();
                        continue;
                    }
                    awaitingIdr = false;
                }

                if (mc == null) continue;

                byte[] payloadBuf = f.data;
                int payloadOff = f.offset;
                int payloadLen = f.length;
                if (f.isKeyframe) {
                    byte[] patched = patchAnnexBIdrZeroLatency(f.data, f.offset, f.length);
                    if (patched != null && patched.length > 4) {
                        payloadBuf = patched;
                        payloadOff = 0;
                        payloadLen = patched.length;
                    }
                }

                int inIdx = mc.dequeueInputBuffer(10_000);
                if (inIdx < 0) {
                    inIdx = mc.dequeueInputBuffer(8_000);
                }
                if (inIdx < 0) {
                    // 丢帧会破坏参考帧链，必须请求 IDR 并从关键帧恢复。
                    awaitingIdr = true;
                    requestKeyframeThrottled();
                    continue;
                }
                ByteBuffer inBuf = mc.getInputBuffer(inIdx);
                if (inBuf == null) {
                    releaseCodecQuiet();
                    awaitingIdr = true;
                    requestKeyframeThrottled();
                    continue;
                }
                inBuf.clear();
                if (payloadLen > inBuf.remaining()) {
                    // 输入缓冲区不足时宁可重置解码器，也不要截断 NAL 产生花屏。
                    // 同时记下所需大小，重建时放大输入缓冲区；否则每个大关键帧都会被丢掉，画面一直黑屏。
                    minInputSize = Math.max(minInputSize, Math.min(payloadLen + payloadLen / 2, 32 * 1024 * 1024));
                    releaseCodecQuiet();
                    awaitingIdr = true;
                    requestKeyframeThrottled();
                    continue;
                }
                inBuf.put(payloadBuf, payloadOff, payloadLen);
                ptsUs += 16_666L;
                long curPts = ptsUs;
                FrameMeta meta = new FrameMeta(
                        System.nanoTime(), f.origW, f.origH, f.frameW, f.frameH, f.cursorShape
                );
                fallbackMeta = meta;
                ptsMetaMap.put(curPts, meta);
                if (ptsMetaMap.size() > 64) {
                    ptsMetaMap.clear();
                    ptsMetaMap.put(curPts, meta);
                }
                int flags = f.isKeyframe ? MediaCodec.BUFFER_FLAG_KEY_FRAME : 0;
                mc.queueInputBuffer(inIdx, 0, payloadLen, curPts, flags);
            } catch (InterruptedException ignored) {
            } catch (Throwable t) {
                Log.w(TAG, "Input decode error, resetting codec: " + t.getMessage());
                releaseCodecQuiet();
                awaitingIdr = true;
                requestKeyframeThrottled();
            }
        }
        releaseCodecQuiet();
    }

    /**
     * Dedicated zero-wait output drainer: blocks directly on hardware DSP output queue
     * and renders every decoded frame within microseconds of completion.
     */
    private void outputLoop() {
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_DISPLAY);
        } catch (Throwable ignored) {}

        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (running.get()) {
            MediaCodec mc = codec;
            if (mc == null) {
                try { Thread.sleep(8); } catch (InterruptedException ignored) { break; }
                continue;
            }
            try {
                int outIdx = mc.dequeueOutputBuffer(info, 16_000);
                if (outIdx >= 0) {
                    boolean render = (info.size > 0);
                    mc.releaseOutputBuffer(outIdx, render);
                    if (render) {
                        FrameMeta meta = ptsMetaMap.remove(info.presentationTimeUs);
                        if (meta == null) meta = fallbackMeta;
                        if (meta.submitNs > 0L) {
                            float ms = (System.nanoTime() - meta.submitNs) / 1_000_000f;
                            if (ms >= 0f && ms < 500f) {
                                lastDecodeMs = (lastDecodeMs <= 0f) ? ms : (lastDecodeMs * 0.65f + ms * 0.35f);
                            }
                        }
                        Callback cb = callback;
                        if (cb != null) {
                            cb.onFrameRendered(
                                    meta.origW, meta.origH,
                                    meta.frameW, meta.frameH,
                                    meta.cursorShape
                            );
                        }
                    }
                } else if (outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    try {
                        Log.i(TAG, "Decoder output format ready: " + mc.getOutputFormat());
                    } catch (Throwable ignored) {}
                }
            } catch (IllegalStateException ignored) {
                // Codec is reconfiguring on inputThread
                try { Thread.sleep(5); } catch (InterruptedException ie) { break; }
            } catch (Throwable t) {
                try { Thread.sleep(8); } catch (InterruptedException ie) { break; }
            }
        }
    }

    /**
     * Rewrite H.264 SPS NALU inside Annex-B IDR access unit with VUI bitstream_restriction:
     * max_num_reorder_frames = 0, max_dec_frame_buffering = 1, num_ref_frames = 1.
     */
    private static byte[] patchAnnexBIdrZeroLatency(byte[] data, int off, int len) {
        try {
            int end = off + len;
            int pos = findStartCode(data, off, end);
            if (pos < 0) return null;

            boolean patchedAnySps = false;
            ByteArrayOutputStream bos = new ByteArrayOutputStream(len + 64);
            if (pos > off) {
                bos.write(data, off, pos - off);
            }

            while (pos < end) {
                int scLen = (pos + 3 < end && data[pos + 2] == 0x00 && data[pos + 3] == 0x01) ? 4 : 3;
                int nalHdr = pos + scLen;
                if (nalHdr >= end) {
                    bos.write(data, pos, end - pos);
                    break;
                }
                int nextSc = findStartCode(data, nalHdr + 1, end);
                int nalEnd = (nextSc >= 0) ? nextSc : end;
                int nalType = data[nalHdr] & 0x1F;

                if (nalType == 7 && (nalEnd - (nalHdr + 1)) > 2) {
                    try {
                        ByteBuffer spsIn = ByteBuffer.wrap(data, nalHdr + 1, nalEnd - (nalHdr + 1));
                        SeqParameterSet sps = H264Utils.readSPS(spsIn);
                        sps.numRefFrames = 1;
                        if (sps.vuiParams == null) {
                            sps.vuiParams = new VUIParameters();
                        }
                        if (sps.vuiParams.bitstreamRestriction == null) {
                            sps.vuiParams.bitstreamRestriction = new VUIParameters.BitstreamRestriction();
                            sps.vuiParams.bitstreamRestriction.motionVectorsOverPicBoundariesFlag = true;
                            sps.vuiParams.bitstreamRestriction.maxBytesPerPicDenom = 2;
                            sps.vuiParams.bitstreamRestriction.maxBitsPerMbDenom = 1;
                            sps.vuiParams.bitstreamRestriction.log2MaxMvLengthHorizontal = 16;
                            sps.vuiParams.bitstreamRestriction.log2MaxMvLengthVertical = 16;
                        }
                        sps.vuiParams.bitstreamRestriction.numReorderFrames = 0;
                        sps.vuiParams.bitstreamRestriction.maxDecFrameBuffering = 1;

                        ByteBuffer escaped = H264Utils.writeSPS(sps, (nalEnd - nalHdr) + 64);
                        bos.write(new byte[]{0x00, 0x00, 0x00, 0x01});
                        bos.write(data[nalHdr]);
                        byte[] spsBytes = new byte[escaped.limit()];
                        escaped.get(spsBytes);
                        bos.write(spsBytes);
                        patchedAnySps = true;
                    } catch (Throwable spsErr) {
                        bos.write(data, pos, nalEnd - pos);
                    }
                } else {
                    bos.write(data, pos, nalEnd - pos);
                }
                pos = nalEnd;
            }
            return patchedAnySps ? bos.toByteArray() : null;
        } catch (Throwable t) {
            return null;
        }
    }

    private static int findStartCode(byte[] d, int from, int end) {
        for (int i = from; i <= end - 3; i++) {
            if (d[i] == 0x00 && d[i + 1] == 0x00) {
                if (d[i + 2] == 0x01) return i;
                if (i + 3 < end && d[i + 2] == 0x00 && d[i + 3] == 0x01) return i;
            }
        }
        return -1;
    }

    private boolean configureCodec(Surface surface, int w, int h) {
        synchronized (codecLock) {
            releaseCodecQuiet();
            if (surface == null || !surface.isValid() || w < 64 || h < 64) return false;
            try {
                MediaCodec mc = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
                MediaFormat fmt = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h);
                fmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, Math.max(minInputSize, Math.max(768 * 1024, w * h)));
                fmt.setInteger(MediaFormat.KEY_PRIORITY, 0);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    fmt.setInteger(MediaFormat.KEY_LOW_LATENCY, 1);
                }
                // vendor instant-decode & zero-DPB options
                fmt.setInteger("vendor.qti-ext-dec-instant-decode.enable", 1);
                fmt.setInteger("vendor.qti-ext-dec-low-latency.enable", 1);
                fmt.setInteger("vendor.rtc-ext-dec-low-latency.enable", 1);
                fmt.setInteger("vendor.low-latency.enable", 1);
                fmt.setInteger("vendor.hisi-ext-low-latency-video-dec.video-scene-for-low-latency-req", 1);
                try {
                    fmt.setInteger(MediaFormat.KEY_OPERATING_RATE, Short.MAX_VALUE);
                } catch (Exception ignored) {}

                mc.configure(fmt, surface, null, 0);
                mc.start();
                ptsMetaMap.clear();
                ptsUs = 0L;
                configuredW = w;
                configuredH = h;
                codec = mc;
                Log.i(TAG, "Configured zero-DPB instant AVC decoder (" + mc.getName() + ") " + w + "x" + h);
                return true;
            } catch (Throwable t) {
                Log.e(TAG, "Failed to configure hardware AVC decoder " + w + "x" + h + ": " + t.getMessage());
                releaseCodecQuiet();
                return false;
            }
        }
    }

    private void releaseCodecQuiet() {
        synchronized (codecLock) {
            MediaCodec mc = codec;
            codec = null;
            configuredW = 0;
            configuredH = 0;
            ptsMetaMap.clear();
            if (mc != null) {
                try { mc.stop(); } catch (Exception ignored) {}
                try { mc.release(); } catch (Exception ignored) {}
            }
        }
    }
}
