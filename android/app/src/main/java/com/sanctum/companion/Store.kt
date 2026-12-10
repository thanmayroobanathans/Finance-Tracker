package com.sanctum.companion

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/**
 * The Sanctum address and the import key, kept in AES-256 EncryptedSharedPreferences — on this device only,
 * like VITals' credential storage. The key is import-only and revocable from the website; no password is stored.
 */
object Store {
    private const val FILE = "sanctum_secure"

    private fun prefs(ctx: Context): SharedPreferences {
        val master = MasterKey.Builder(ctx)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        return EncryptedSharedPreferences.create(
            ctx, FILE, master,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    fun base(ctx: Context): String = prefs(ctx).getString("base", "") ?: ""
    fun token(ctx: Context): String = prefs(ctx).getString("token", "") ?: ""
    fun isConfigured(ctx: Context): Boolean = base(ctx).isNotBlank() && token(ctx).isNotBlank()

    fun save(ctx: Context, base: String, token: String) {
        prefs(ctx).edit()
            .putString("base", base.trim().trimEnd('/'))
            .putString("token", token.trim())
            .apply()
    }

    fun clear(ctx: Context) {
        prefs(ctx).edit().clear().apply()
    }
}
