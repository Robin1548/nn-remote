package com.yg.nnremote.core;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * NNP2 控制通道的 AES-256-GCM 实现。
 *
 * 与主机端 nnp_secure.py 的字节流保持一致：
 * key = SHA256("nnp2-ctrl-v1:" + token + sid)
 * nonce = 8 字节 0 + 4 字节大端 sequence
 */
public final class NnpSecure {
    public static final int TAG_BYTES = 16;
    private static final byte[] DOMAIN = "nnp2-ctrl-v1:".getBytes(StandardCharsets.UTF_8);
    private static final int TAG_BITS = TAG_BYTES * 8;

    private static final ThreadLocal<Cipher> CIPHER = new ThreadLocal<Cipher>() {
        @Override protected Cipher initialValue() {
            try {
                return Cipher.getInstance("AES/GCM/NoPadding");
            } catch (Exception e) {
                throw new IllegalStateException("AES/GCM unavailable", e);
            }
        }
    };

    private NnpSecure() {}

    public static byte[] deriveKey(String token, byte[] sid) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            md.update(DOMAIN);
            md.update((token == null ? "" : token).getBytes(StandardCharsets.UTF_8));
            md.update(sid);
            return md.digest();
        } catch (Exception e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    public static byte[] nonce(int seq) {
        return ByteBuffer.allocate(12).putLong(0L).putInt(seq).array();
    }

    /**
     * 把密文（含 GCM tag）直接写入 out[outOffset..]，避免再分配一份 JSON 密文数组。
     * out 必须至少有 plaintext.length + {@link #TAG_BYTES} 字节空间。
     *
     * @return 写入的密文字节数（plaintext.length + TAG_BYTES）
     */
    public static int encryptInto(byte[] key, int seq, byte[] aad, int aadLen,
                                  byte[] plaintext, byte[] out, int outOffset) throws Exception {
        Cipher c = CIPHER.get();
        c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"),
                new GCMParameterSpec(TAG_BITS, nonce(seq)));
        if (aadLen > 0) c.updateAAD(aad, 0, aadLen);
        return c.doFinal(plaintext, 0, plaintext.length, out, outOffset);
    }

    public static byte[] encrypt(byte[] key, int seq, byte[] aad, byte[] plaintext) throws Exception {
        byte[] out = new byte[plaintext.length + TAG_BYTES];
        encryptInto(key, seq, aad, aad.length, plaintext, out, 0);
        return out;
    }

    public static byte[] decrypt(byte[] key, int seq, byte[] aad, byte[] ciphertext) {
        try {
            Cipher c = CIPHER.get();
            c.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"),
                    new GCMParameterSpec(TAG_BITS, nonce(seq)));
            c.updateAAD(aad);
            return c.doFinal(ciphertext);
        } catch (Exception e) {
            return null;
        }
    }
}
