package com.yg.nnremote.core;

import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.webkit.MimeTypeMap;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;

/**
 * 把文件保存到系统下载目录：
 * - Android 10+ 用 MediaStore，遵守分区存储，不需要 WRITE_EXTERNAL_STORAGE；
 * - Android 9 及以下保存到应用专属外部目录，也不需要存储权限。
 */
public final class DownloadHelper {
    public interface Writer {
        void writeTo(OutputStream out) throws Exception;
    }

    private DownloadHelper() {}

    public static String saveToDownloads(Context ctx, String requestedName, Writer writer) throws Exception {
        String safeName = sanitize(requestedName);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            Uri pendingUri = null;
            try {
                ContentValues values = new ContentValues();
                values.put(MediaStore.MediaColumns.DISPLAY_NAME, safeName);
                String ext = MimeTypeMap.getFileExtensionFromUrl(safeName);
                String mime = ext == null || ext.isEmpty()
                        ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
                if (mime != null) values.put(MediaStore.MediaColumns.MIME_TYPE, mime);
                values.put(MediaStore.MediaColumns.RELATIVE_PATH,
                        Environment.DIRECTORY_DOWNLOADS + "/nnRemote");
                values.put(MediaStore.MediaColumns.IS_PENDING, 1);
                pendingUri = ctx.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                if (pendingUri == null) throw new IOException("无法创建下载文件");
                try (OutputStream os = ctx.getContentResolver().openOutputStream(pendingUri)) {
                    if (os == null) throw new IOException("无法打开下载文件");
                    writer.writeTo(os);
                }
                ContentValues done = new ContentValues();
                done.put(MediaStore.MediaColumns.IS_PENDING, 0);
                ctx.getContentResolver().update(pendingUri, done, null, null);
                pendingUri = null;
                return "Download/nnRemote/" + safeName;
            } finally {
                if (pendingUri != null) {
                    try { ctx.getContentResolver().delete(pendingUri, null, null); } catch (Exception ignored) {}
                }
            }
        }

        File base = ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        File dir = new File(base == null ? ctx.getFilesDir() : base, "nnRemote");
        if (!dir.exists() && !dir.mkdirs()) throw new IOException("无法创建目录");
        File outFile = new File(dir, sanitize(safeName));
        try (FileOutputStream fos = new FileOutputStream(outFile)) {
            writer.writeTo(fos);
        }
        return outFile.getAbsolutePath();
    }

    static String sanitize(String name) {
        String safe = name == null ? "" : name.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_").trim();
        while (safe.startsWith(".")) safe = safe.substring(1).trim();
        while (safe.endsWith(".")) safe = safe.substring(0, safe.length() - 1).trim();
        if (safe.isEmpty() || ".".equals(safe) || "..".equals(safe)) {
            return "download";
        }
        return safe;
    }
}
