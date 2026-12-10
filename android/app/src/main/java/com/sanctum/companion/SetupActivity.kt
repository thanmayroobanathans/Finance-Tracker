package com.sanctum.companion

import android.content.Intent
import android.os.Bundle
import android.util.Base64
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.sanctum.companion.databinding.ActivitySetupBinding

/**
 * First screen: pair the app with the student's Sanctum account. They paste the pairing code
 * (address + import key, base64) created at Sanctum › VTOP › Permissions › Android app, or type
 * the two fields. No VTOP or Sanctum password is entered here.
 */
class SetupActivity : AppCompatActivity() {
    private lateinit var b: ActivitySetupBinding

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // If already paired, go straight to VTOP.
        if (Store.isConfigured(this)) {
            startActivity(Intent(this, MainActivity::class.java))
            finish()
            return
        }
        b = ActivitySetupBinding.inflate(layoutInflater)
        setContentView(b.root)

        b.decode.setOnClickListener {
            val parts = decodePairing(b.pairing.text.toString())
            if (parts == null) {
                Toast.makeText(this, R.string.bad_pairing, Toast.LENGTH_LONG).show()
            } else {
                b.base.setText(parts.first)
                b.token.setText(parts.second)
            }
        }

        b.save.setOnClickListener {
            val base = b.base.text.toString().trim().trimEnd('/')
            val token = b.token.text.toString().trim()
            if (!base.startsWith("https://") || token.isBlank()) {
                Toast.makeText(this, R.string.no_config, Toast.LENGTH_LONG).show()
                return@setOnClickListener
            }
            Store.save(this, base, token)
            startActivity(Intent(this, MainActivity::class.java))
            finish()
        }
    }

    /** A pairing code is base64url of "address\nkey". Returns (address, key) or null. */
    private fun decodePairing(code: String): Pair<String, String>? {
        return try {
            val decoded = String(Base64.decode(code.trim(), Base64.URL_SAFE), Charsets.UTF_8)
            val lines = decoded.split("\n")
            val base = lines.getOrNull(0)?.trim()?.trimEnd('/') ?: return null
            val token = lines.getOrNull(1)?.trim() ?: return null
            if (!base.startsWith("https://") || token.isBlank()) null else Pair(base, token)
        } catch (e: Exception) {
            null
        }
    }
}
