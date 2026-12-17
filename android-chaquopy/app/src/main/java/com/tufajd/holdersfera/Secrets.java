package com.tufajd.holdersfera;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Шифрование секретов `.env` ключом Android Keystore (AES-256-GCM).
 *
 * Ключ живёт только в приложении и не переносится с общей памяти: файл
 * `Settings/.env` на /sdcard хранит значения секретных полей как `enc:v1:…`.
 * При удалении данных приложения ключ теряется — секреты нужно ввести заново.
 */
final class Secrets {

    private static final String TAG = "HolderSfera";
    private static final String KEYSTORE = "AndroidKeyStore";
    private static final String ALIAS = "holder_env_secrets";
    private static final String PREFIX = "enc:v1:";
    private static final String TRANSFORM = "AES/GCM/NoPadding";
    private static final int TAG_BITS = 128;
    private static final int IV_BYTES = 12;
    private static final int FLAGS = Base64.NO_WRAP | Base64.URL_SAFE | Base64.NO_PADDING;

    private Secrets() {
    }

    static boolean isEncrypted(String value) {
        return value != null && value.startsWith(PREFIX);
    }

    /** Зашифровать строку; null — если Keystore недоступен (тогда значение остаётся открытым). */
    static String encrypt(Context context, String plain) {
        if (plain == null) {
            return null;
        }
        try {
            Cipher cipher = Cipher.getInstance(TRANSFORM);
            cipher.init(Cipher.ENCRYPT_MODE, key(context));
            byte[] iv = cipher.getIV();
            byte[] body = cipher.doFinal(plain.getBytes(StandardCharsets.UTF_8));
            byte[] out = new byte[iv.length + body.length];
            System.arraycopy(iv, 0, out, 0, iv.length);
            System.arraycopy(body, 0, out, iv.length, body.length);
            return PREFIX + Base64.encodeToString(out, FLAGS);
        } catch (Exception e) {
            Log.w(TAG, "env secret encrypt failed; value kept plaintext", e);
            return null;
        }
    }

    /** Расшифровать `enc:v1:…`; для открытого значения вернуть его как есть; null — ключ не подошёл. */
    static String decrypt(Context context, String blob) {
        if (!isEncrypted(blob)) {
            return blob;
        }
        try {
            byte[] raw = Base64.decode(blob.substring(PREFIX.length()), FLAGS);
            if (raw.length <= IV_BYTES) {
                return null;
            }
            Cipher cipher = Cipher.getInstance(TRANSFORM);
            cipher.init(Cipher.DECRYPT_MODE, key(context), new GCMParameterSpec(TAG_BITS, raw, 0, IV_BYTES));
            return new String(cipher.doFinal(raw, IV_BYTES, raw.length - IV_BYTES), StandardCharsets.UTF_8);
        } catch (Exception e) {
            Log.w(TAG, "env secret decrypt failed", e);
            return null;
        }
    }

    private static SecretKey key(Context context) throws Exception {
        KeyStore ks = KeyStore.getInstance(KEYSTORE);
        ks.load(null);
        if (ks.containsAlias(ALIAS)) {
            return (SecretKey) ks.getKey(ALIAS, null);
        }
        KeyGenerator gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE);
        gen.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build());
        return gen.generateKey();
    }
}
