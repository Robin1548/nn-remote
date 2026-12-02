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
    private static final byte[] DOMAIN = "nnp2-ctrl-v1:".getBytes(StandardCharsets.UTF_8);
    private static final int TAG_BITS = 128;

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

    public static byte[] encrypt(byte[] key, int seq, byte[] aad, byte[] plaintext) throws Exception {
        Cipher c = CIPHER.get();
        c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"),
                new GCMParameterSpec(TAG_BITS, nonce(seq)));
        c.updateAAD(aad);
        return c.doFinal(plaintext);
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
