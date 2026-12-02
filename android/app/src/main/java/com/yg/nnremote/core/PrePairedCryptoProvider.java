package com.yg.nnremote.core;

import android.content.Context;
import android.util.Base64;

import com.limelight.nvstream.http.LimelightCryptoProvider;

import org.bouncycastle.asn1.x500.X500Name;
import org.bouncycastle.cert.X509v3CertificateBuilder;
import org.bouncycastle.cert.jcajce.JcaX509CertificateConverter;
import org.bouncycastle.cert.jcajce.JcaX509v3CertificateBuilder;
import org.bouncycastle.operator.ContentSigner;
import org.bouncycastle.operator.jcajce.JcaContentSignerBuilder;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.PrivateKey;
import java.security.SecureRandom;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Date;

/**
 * Sunshine 备用引擎的客户端证书。
 * 首次使用时在本机生成 RSA-2048 自签证书，保存在 App 私有目录（每台手机各不相同，不再随 APK 分发私钥）。
 * 电脑端要信任它：在 App 里配对时会把证书上传给主机，主机用 scripts/register_sunshine_client.py 写入 Sunshine。
 */
public class PrePairedCryptoProvider implements LimelightCryptoProvider {
    private static final String CERT_FILE = "client_cert.pem";
    private static final String KEY_FILE = "client_key.pem";

    private final X509Certificate cert;
    private final PrivateKey privateKey;
    private final byte[] pemCertBytes;

    public PrePairedCryptoProvider(Context ctx) {
        try {
            File dir = ctx.getFilesDir();
            File certF = new File(dir, CERT_FILE);
            File keyF = new File(dir, KEY_FILE);
            if (!certF.exists() || !keyF.exists()) generate(certF, keyF);

            pemCertBytes = Files.readAllBytes(certF.toPath());
            CertificateFactory cf = CertificateFactory.getInstance("X.509");
            cert = (X509Certificate) cf.generateCertificate(new ByteArrayInputStream(pemCertBytes));

            String keyPem = new String(Files.readAllBytes(keyF.toPath()), StandardCharsets.UTF_8);
            String clean = keyPem
                    .replace("-----BEGIN PRIVATE KEY-----", "")
                    .replace("-----END PRIVATE KEY-----", "")
                    .replaceAll("\\s+", "");
            byte[] der = Base64.decode(clean, Base64.DEFAULT);
            privateKey = KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(der));
        } catch (Exception e) {
            throw new RuntimeException("Failed to load client cert/key", e);
        }
    }

    /** 当前手机的客户端证书 PEM（配对时上传给电脑）。 */
    public static String clientCertPem(Context ctx) {
        return new String(new PrePairedCryptoProvider(ctx).pemCertBytes, StandardCharsets.UTF_8);
    }

    private static void generate(File certF, File keyF) throws Exception {
        KeyPairGenerator kpg = KeyPairGenerator.getInstance("RSA");
        kpg.initialize(2048, new SecureRandom());
        KeyPair kp = kpg.generateKeyPair();
        X500Name name = new X500Name("CN=NVIDIA GameStream Client");
        long now = System.currentTimeMillis();
        X509v3CertificateBuilder b = new JcaX509v3CertificateBuilder(
                name, new BigInteger(64, new SecureRandom()),
                new Date(now - 86_400_000L), new Date(now + 20L * 365 * 86_400_000L),
                name, kp.getPublic());
        ContentSigner signer = new JcaContentSignerBuilder("SHA256withRSA").build(kp.getPrivate());
        X509Certificate c = new JcaX509CertificateConverter().getCertificate(b.build(signer));
        write(certF, pem("CERTIFICATE", c.getEncoded()));
        write(keyF, pem("PRIVATE KEY", kp.getPrivate().getEncoded()));
    }

    private static String pem(String type, byte[] der) {
        return "-----BEGIN " + type + "-----\n"
                + Base64.encodeToString(der, Base64.DEFAULT)
                + "-----END " + type + "-----\n";
    }

    private static void write(File f, String s) throws Exception {
        try (FileOutputStream fos = new FileOutputStream(f)) {
            fos.write(s.getBytes(StandardCharsets.UTF_8));
        }
    }

    @Override public X509Certificate getClientCertificate() { return cert; }
    @Override public PrivateKey getClientPrivateKey() { return privateKey; }
    @Override public byte[] getPemEncodedClientCertificate() { return pemCertBytes; }
    @Override public String encodeBase64String(byte[] data) { return Base64.encodeToString(data, Base64.NO_WRAP); }
}
