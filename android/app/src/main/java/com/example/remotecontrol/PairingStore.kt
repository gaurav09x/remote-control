package com.example.remotecontrol

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Saves the laptop details after the first connect so the user does not type
 * them again. The blob is encrypted with a key that lives in the Android
 * Keystore and never leaves it, so the prefs file alone is not readable.
 */
object PairingStore {
    data class Saved(
        val host: String,
        val port: Int,
        val code: String,
        val hostId: String,
        val mac: String = "",
        val helperPort: Int = 47822,
        val tailscale: String = "",
        val lanFallback: Boolean = false,
    )

    private const val PREFS = "pairing"
    private const val KEY_BLOB = "laptop"
    private const val KEYSTORE = "AndroidKeyStore"
    private const val ALIAS = "rc_pairing_key"

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(
                ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    fun save(ctx: Context, saved: Saved) {
        try {
            val plain = JSONObject().apply {
                put("host", saved.host)
                put("port", saved.port)
                put("code", saved.code)
                put("hostId", saved.hostId)
                put("mac", saved.mac)
                put("helperPort", saved.helperPort)
                put("tailscale", saved.tailscale)
                put("lanFallback", saved.lanFallback)
            }.toString().toByteArray(Charsets.UTF_8)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key())
            val ct = cipher.doFinal(plain)
            val blob = JSONObject().apply {
                put("iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
                put("ct", Base64.encodeToString(ct, Base64.NO_WRAP))
            }.toString()
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putString(KEY_BLOB, blob).apply()
        } catch (_: Exception) {
            // Saving is a convenience; a failure must not block connecting.
        }
    }

    fun load(ctx: Context): Saved? {
        return try {
            val blob = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getString(KEY_BLOB, null) ?: return null
            val o = JSONObject(blob)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(
                Cipher.DECRYPT_MODE, key(),
                GCMParameterSpec(128, Base64.decode(o.getString("iv"), Base64.NO_WRAP))
            )
            val plain = String(
                cipher.doFinal(Base64.decode(o.getString("ct"), Base64.NO_WRAP)),
                Charsets.UTF_8
            )
            val p = JSONObject(plain)
            // mac, helperPort, tailscale and lanFallback are new in 0.7.0;
            // old saved blobs load with safe defaults.
            Saved(
                p.getString("host"), p.getInt("port"),
                p.getString("code"), p.getString("hostId"),
                p.optString("mac", ""),
                p.optInt("helperPort", 47822),
                p.optString("tailscale", ""),
                p.optBoolean("lanFallback", false),
            )
        } catch (_: Exception) {
            null
        }
    }
}
