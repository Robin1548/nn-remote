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
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.locks.ReentrantReadWriteLock;

/**
 * 低延迟硬件 H.264 (Annex-B) MediaCodec 解码器：
 * 1. 对每个 IDR 关键帧内的 SPS NALU 动态重写 VUI bitstream_restriction：
 *    num_ref_frames = 1, max_num_reorder_frames = 0, max_dec_frame_buffering = 1。
 * 2. 启用芯片厂私有瞬时解码键与 Android 11+ KEY_LOW_LATENCY。
 * 3. 使用 ReentrantReadWriteLock 严格保护 MediaCodec 生命周期：
 *    - inputLoop / outputLoop 并发持读锁执行低超时(8ms)编解码队列操作，零性能损失；
 *    - detachSurface / stop / configureCodec 持写锁同步停止并释放 MediaCodec，彻底杜绝
 *      SurfaceTexture 销毁时跨线程向已释放 Surface 渲染引发的 Native Crash。
 * 4. sessionGen 代次隔离确保重复 start/stop 绝不复活旧线程。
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
    private final AtomicInteger sessionGen = new AtomicInteger(0);
    private final BlockingQueue<EncodedFrame> queue = new LinkedBlockingQueue<>();
    private final ConcurrentHashMap<Long, FrameMeta> ptsMetaMap = new ConcurrentHashMap<>();
    private final Object surfaceLock = new Object();
    private final ReentrantReadWriteLock codecRwLock = new ReentrantReadWriteLock();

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
        stop();
        this.callback = cb;
        queue.clear();
        ptsMetaMap.clear();
        awaitingIdr = true;
        final int gen = sessionGen.incrementAndGet();
        running.set(true);

        inputThread = new Thread(() -> inputLoop(gen), "NN-H264In-" + gen);
        inputThread.setPriority(Thread.MAX_PRIORITY);
        outputThread = new Thread(() -> outputLoop(gen), "NN-H264Out-" + gen);
        outputThread.setPriority(Thread.MAX_PRIORITY);
        inputThread.start();
        outputThread.start();
    }

    public synchronized void stop() {
        sessionGen.incrementAndGet();
        running.set(false);
        callback = null;
        queue.clear();
        ptsMetaMap.clear();
        Thread ti = inputThread;
        Thread to = outputThread;
        inputThread = null;
        outputThread = null;
        if (ti != null) ti.interrupt();
        if (to != null) to.interrupt();
        // 写锁同步释放 MediaCodec，确保在方法返回前没有任何读写线程仍在使用旧解码器或 Surface
        releaseCodecQuiet();
        joinQuiet(ti, 250L);
        joinQuiet(to, 250L);
    }

    private static void joinQuiet(Thread t, long ms) {
        if (t == null || t == Thread.currentThread()) return;
        try { t.join(ms); } catch (InterruptedException ignored) {}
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

    /**
     * 同步解绑 Surface 并立即在写锁下释放绑定的 MediaCodec，
     * 防止 onSurfaceTextureDestroyed 紧接着 release() Surface 时触发 Native Crash。
     */
    public void detachSurface() {
        synchronized (surfaceLock) {
            outputSurface = null;
            surfaceChanged = true;
            awaitingIdr = true;
        }
        queue.clear();
        releaseCodecQuiet();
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

    private boolean isSessionAlive(int gen) {
        return running.get() && sessionGen.get() == gen;
    }

    private void inputLoop(int gen) {
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_DISPLAY);
        } catch (Throwable ignored) {}

        while (isSessionAlive(gen)) {
            try {
                if (surfaceChanged) {
                    synchronized (surfaceLock) {
                        surfaceChanged = false;
                    }
                    releaseCodecQuiet();
                    awaitingIdr = true;
                }

                EncodedFrame f = queue.poll(50, TimeUnit.MILLISECONDS);
                if (f == null || !isSessionAlive(gen)) continue;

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
                    awaitingIdr = false;
                } else if (awaitingIdr) {
                    if (!f.isKeyframe) {
                        requestKeyframeThrottled();
                        continue;
                    }
                    awaitingIdr = false;
                }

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

                boolean needReset = false;
                boolean needKf = false;
                codecRwLock.readLock().lock();
                try {
                    if (!isSessionAlive(gen)) break;
                    mc = codec;
                    if (mc == null) continue;
                    int inIdx = mc.dequeueInputBuffer(8_000);
                    if (inIdx < 0) {
                        inIdx = mc.dequeueInputBuffer(6_000);
                    }
                    if (inIdx < 0) {
                        awaitingIdr = true;
                        needKf = true;
                    } else {
                        ByteBuffer inBuf = mc.getInputBuffer(inIdx);
                        if (inBuf == null) {
                            needReset = true;
                            needKf = true;
                        } else {
                            inBuf.clear();
                            if (payloadLen > inBuf.remaining()) {
                                minInputSize = Math.max(minInputSize,
                                        Math.min(payloadLen + payloadLen / 2, 32 * 1024 * 1024));
                                needReset = true;
                                needKf = true;
                            } else {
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
                            }
                        }
                    }
                } finally {
                    codecRwLock.readLock().unlock();
                }

                if (needReset) {
                    releaseCodecQuiet();
                    awaitingIdr = true;
                }
                if (needKf) {
                    requestKeyframeThrottled();
                }
            } catch (InterruptedException ignored) {
                if (!isSessionAlive(gen)) break;
            } catch (Throwable t) {
                if (!isSessionAlive(gen)) break;
                Log.w(TAG, "Input decode error, resetting codec: " + t.getMessage());
                releaseCodecQuiet();
                awaitingIdr = true;
                requestKeyframeThrottled();
            }
        }
    }

    /**
     * Dedicated zero-wait output drainer: 持读锁安全出队渲染，与 detachSurface/stop 的写锁互斥。
     */
    private void outputLoop(int gen) {
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_DISPLAY);
        } catch (Throwable ignored) {}

        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (isSessionAlive(gen)) {
            if (codec == null) {
                try { Thread.sleep(8); } catch (InterruptedException ignored) { break; }
                continue;
            }
            FrameMeta renderedMeta = null;
            codecRwLock.readLock().lock();
            try {
                if (!isSessionAlive(gen)) break;
                MediaCodec mc = codec;
                if (mc == null) continue;
                int outIdx = mc.dequeueOutputBuffer(info, 8_000);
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
                        renderedMeta = meta;
                    }
                } else if (outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    try {
                        Log.i(TAG, "Decoder output format ready: " + mc.getOutputFormat());
                    } catch (Throwable ignored) {}
                }
            } catch (IllegalStateException ignored) {
                // Codec is reconfiguring or released
            } catch (Throwable t) {
                if (!isSessionAlive(gen)) break;
            } finally {
                codecRwLock.readLock().unlock();
            }

            if (renderedMeta != null && isSessionAlive(gen)) {
                Callback cb = callback;
                if (cb != null) {
                    cb.onFrameRendered(
                            renderedMeta.origW, renderedMeta.origH,
                            renderedMeta.frameW, renderedMeta.frameH,
                            renderedMeta.cursorShape
                    );
                }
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
        codecRwLock.writeLock().lock();
        try {
            releaseCodecLocked();
            synchronized (surfaceLock) {
                if (outputSurface != surface) return false;
            }
            if (surface == null || !surface.isValid() || w < 64 || h < 64) return false;
            MediaCodec mc = null;
            try {
                mc = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
                MediaFormat fmt = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h);
                fmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, Math.max(minInputSize, Math.max(768 * 1024, w * h)));
                fmt.setInteger(MediaFormat.KEY_PRIORITY, 0);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    fmt.setInteger(MediaFormat.KEY_LOW_LATENCY, 1);
                }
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
                if (mc != null) {
                    try { mc.stop(); } catch (Exception ignored) {}
                    try { mc.release(); } catch (Exception ignored) {}
                }
                releaseCodecLocked();
                return false;
            }
        } finally {
            codecRwLock.writeLock().unlock();
        }
    }

    private void releaseCodecQuiet() {
        codecRwLock.writeLock().lock();
        try {
            releaseCodecLocked();
        } finally {
            codecRwLock.writeLock().unlock();
        }
    }

    private void releaseCodecLocked() {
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
