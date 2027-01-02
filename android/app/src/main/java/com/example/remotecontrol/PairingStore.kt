package com.example.remotecontrol

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Saves the laptop details after the first connect so the user does not type
 * them again. A list of laptops is kept (#24); each entry is encrypted on its
 * own with a key that lives in the Android Keystore and never leaves it, so
 * the prefs file alone is not readable. The list and the last used laptop are
 * kept unencrypted (keys, address and name only).
 *
 * An old single-laptop blob ("laptop") is migrated into the list on first
 * read.
 */
object PairingStore {
    private const val PREFS = "pairing"
    private const val KEY_BLOB = "laptop"
    private const val KEY_LIST = "laptops"
    private const val KEY_QUALITY = "quality_index"
    private const val KEY_PHONE_ID = "phone_id"
    private const val KEY_GUIDE_SEEN = "guide_seen"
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

    private fun encrypt(plain: String): String? {
        return try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key())
            val ct = cipher.doFinal(plain.toByteArray(Charsets.UTF_8))
            JSONObject().apply {
                put("iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
                put("ct", Base64.encodeToString(ct, Base64.NO_WRAP))
            }.toString()
        } catch (_: Exception) {
            null
        }
    }

    private fun decrypt(blob: String): String? {
        return try {
            val o = JSONObject(blob)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(
                Cipher.DECRYPT_MODE, key(),
                GCMParameterSpec(128, Base64.decode(o.getString("iv"), Base64.NO_WRAP))
            )
            String(
                cipher.doFinal(Base64.decode(o.getString("ct"), Base64.NO_WRAP)),
                Charsets.UTF_8
            )
        } catch (_: Exception) {
            null
        }
    }

    private fun savedToJson(saved: Saved): String =
        JSONObject().apply {
            put("name", saved.name)
            put("host", saved.host)
            put("port", saved.port)
            put("code", saved.code)
            put("hostId", saved.hostId)
            put("mac", saved.mac)
            put("helperPort", saved.helperPort)
            put("tailscale", saved.tailscale)
            put("lanFallback", saved.lanFallback)
            put("relay", saved.relay)
            put("room", saved.room)
            // org.json refuses NaN, so a missing ping is left out.
            if (!saved.lastPingMs.isNaN()) put("lastPingMs", saved.lastPingMs)
            put("lastPath", saved.lastPath)
            put("monitor", saved.monitor)
        }.toString()

    private fun savedFromJson(plain: String): Saved? {
        return try {
            val p = JSONObject(plain)
            val host = p.getString("host")
            val hostId = p.getString("hostId")
            // mac, helperPort, tailscale and lanFallback are new in 0.7.0;
            // old saved blobs load with safe defaults.
            Saved(
                name = p.optString("name", ""),
                host = host, port = p.getInt("port"),
                code = p.getString("code"), hostId = hostId,
                mac = p.optString("mac", ""),
                helperPort = p.optInt("helperPort", DEFAULT_HELPER_PORT),
                tailscale = p.optString("tailscale", ""),
                lanFallback = p.optBoolean("lanFallback", false),
                relay = p.optString("relay", ""),
                room = p.optString("room", ""),
                lastPingMs = p.optDouble("lastPingMs", Double.NaN),
                lastPath = p.optString("lastPath", ""),
                monitor = p.optInt("monitor", 0).coerceIn(0, 255),
            )
        } catch (_: Exception) {
            null
        }
    }

    private fun decodeList(blob: String): LaptopList? {
        return try {
            val o = JSONObject(blob)
            val arr = o.optJSONArray("entries") ?: return null
            val laptops = ArrayList<Saved>()
            for (i in 0 until arr.length()) {
                val entry = arr.optJSONObject(i) ?: continue
                val plain = decrypt(entry.optString("blob", "")) ?: continue
                savedFromJson(plain)?.let { laptops.add(it) }
            }
            if (laptops.isEmpty()) return null
            LaptopList(laptops).select(o.optString("active", ""))
        } catch (_: Exception) {
            null
        }
    }

    private fun encodeList(list: LaptopList): String {
        val arr = JSONArray()
        for (s in list.laptops) {
            val blob = encrypt(savedToJson(s)) ?: continue
            arr.put(JSONObject().put("blob", blob))
        }
        return JSONObject().apply {
            put("active", list.active)
            put("entries", arr)
        }.toString()
    }

    /** All saved laptops and the last used one. Empty list if none. */
    fun loadList(ctx: Context): LaptopList {
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        prefs.getString(KEY_LIST, null)?.let { blob ->
            decodeList(blob)?.let { return it }
        }
        // Migrate the old single-laptop blob into the list on first read.
        val old = prefs.getString(KEY_BLOB, null) ?: return LaptopList()
        val plain = decrypt(old) ?: return LaptopList()
        val saved = savedFromJson(plain) ?: return LaptopList()
        val list = LaptopList.fromSingle(saved)
        val encoded = encodeList(list)
        if (prefs.edit().putString(KEY_LIST, encoded).remove(KEY_BLOB).commit()) {
            return list
        }
        return list
    }

    fun saveList(ctx: Context, list: LaptopList) {
        try {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putString(KEY_LIST, encodeList(list)).apply()
        } catch (_: Exception) {
            // Saving is a convenience; a failure must not block connecting.
        }
    }

    /** Add or replace a laptop and make it the last used one. */
    fun upsert(ctx: Context, saved: Saved): LaptopList {
        val list = loadList(ctx).upsert(saved)
        saveList(ctx, list)
        return list
    }

    fun remove(ctx: Context, key: String): LaptopList {
        val list = loadList(ctx).remove(key)
        saveList(ctx, list)
        return list
    }

    fun rename(ctx: Context, key: String, name: String): LaptopList {
        val list = loadList(ctx).rename(key, name)
        saveList(ctx, list)
        return list
    }

    fun select(ctx: Context, key: String): LaptopList {
        val list = loadList(ctx).select(key)
        saveList(ctx, list)
        return list
    }

    /** Save a new pairing code for a saved laptop (#94). */
    fun updateCode(ctx: Context, key: String, code: String): LaptopList {
        val list = loadList(ctx).updateCode(key, code)
        saveList(ctx, list)
        return list
    }

    /** Remove every saved laptop and the legacy single-laptop blob. */
    fun clearAll(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .remove(KEY_BLOB).remove(KEY_LIST).apply()
    }

    /** True after the first-run connection guide was shown or bypassed (#176). */
    fun loadGuideSeen(ctx: Context): Boolean =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getBoolean(KEY_GUIDE_SEEN, false)

    /** Remember that the first-run connection guide will not show again (#176). */
    fun saveGuideSeen(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit().putBoolean(KEY_GUIDE_SEEN, true).apply()
    }

    /** Save the last ping and path for a saved laptop (#140). */
    fun updateLastLink(ctx: Context, key: String, pingMs: Double, path: String): LaptopList {
        val list = loadList(ctx).updateLastLink(key, pingMs, path)
        saveList(ctx, list)
        return list
    }

    /** Save the chosen monitor index for a saved laptop (#136). */
    fun updateMonitor(ctx: Context, key: String, index: Int): LaptopList {
        val list = loadList(ctx).updateMonitor(key, index)
        saveList(ctx, list)
        return list
    }

    /** Old single-laptop API: save the active laptop. */
    /** Clamp a stored quality index to the available presets. */
    fun sanitizeQualityIndex(value: Int, presetCount: Int, default: Int = 2): Int =
        if (presetCount <= 0) default else value.coerceIn(0, presetCount - 1)

    fun loadQualityIndex(ctx: Context, presetCount: Int, default: Int = 2): Int {
        val stored = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getInt(KEY_QUALITY, default)
        return sanitizeQualityIndex(stored, presetCount, default)
    }

    fun saveQualityIndex(ctx: Context, index: Int) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putInt(KEY_QUALITY, index).apply()
    }

    /** True when the last session to this laptop fell back from HEVC (PR 4). */
    fun loadSkipHevc(ctx: Context, key: String): Boolean =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getBoolean("skip_hevc_$key", false)

    /** Remember that this laptop should send H.264 from the start (PR 4). */
    fun saveSkipHevc(ctx: Context, key: String, skip: Boolean) {
        try {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putBoolean("skip_hevc_$key", skip).apply()
        } catch (_: Exception) {
        }
    }

    /** Forget the saved preset, e.g. when a different laptop is picked. */
    fun resetQualityIndex(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .remove(KEY_QUALITY).apply()
    }

    /** Phone id (16 hex chars) sent in HELLO for pairing approval (#58).
     *  Made once and kept, so the laptop asks the user only the first time. */
    fun phoneIdHex(ctx: Context): String {
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val saved = prefs.getString(KEY_PHONE_ID, null)
        if (!saved.isNullOrEmpty() && saved.length == 16) return saved
        val bytes = ByteArray(8)
        java.security.SecureRandom().nextBytes(bytes)
        val hex = bytes.joinToString("") { "%02x".format(it) }
        prefs.edit().putString(KEY_PHONE_ID, hex).apply()
        return hex
    }

    fun loadAutoLockOnLeave(ctx: Context): Boolean =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getBoolean("auto_lock_on_leave", false)

    fun saveAutoLockOnLeave(ctx: Context, on: Boolean) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putBoolean("auto_lock_on_leave", on).apply()
    }

    fun save(ctx: Context, saved: Saved) {
        upsert(ctx, saved)
    }

    /** Old single-laptop API: the last used laptop. */
    fun load(ctx: Context): Saved? = loadList(ctx).activeLaptop()
}
