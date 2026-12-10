package com.sanctum.companion

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.snackbar.Snackbar
import com.sanctum.companion.databinding.ActivityMainBinding
import org.json.JSONObject
import org.json.JSONTokener
import java.io.BufferedReader
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * Opens VTOP in a WebView so the student logs in themselves, on their own device and IP (where VTOP
 * shows its simple picture CAPTCHA, not the data-centre reCAPTCHA). No automation of the login, no
 * CAPTCHA solving. "Sync this page" reads the academic tables on the current page and posts them to the
 * student's Sanctum account with their import key. VTOP credentials are typed into VTOP's own page only.
 */
class MainActivity : AppCompatActivity() {
    private lateinit var b: ActivityMainBinding
    private val io = Executors.newSingleThreadExecutor()
    private var captureJs: String = ""

    companion object {
        const val VTOP_URL = "https://vtop.vit.ac.in/vtop/open/page"
        const val MOBILE_UA = "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 " +
            "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!Store.isConfigured(this)) {
            startActivity(Intent(this, SetupActivity::class.java))
            finish()
            return
        }
        b = ActivityMainBinding.inflate(layoutInflater)
        setContentView(b.root)
        captureJs = assets.open("capture.js").bufferedReader().use { it.readText() }

        b.web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            userAgentString = MOBILE_UA
        }
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(b.web, true)

        b.web.webViewClient = object : WebViewClient() {
            override fun onPageStarted(v: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                b.progress.visibility = View.VISIBLE
            }
            override fun onPageFinished(v: WebView?, url: String?) {
                b.progress.visibility = View.GONE
            }
        }
        b.web.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(v: WebView?, newProgress: Int) {
                b.progress.progress = newProgress
            }
        }

        b.sync.setOnClickListener { syncCurrentPage() }
        b.home.setOnClickListener { b.web.loadUrl(VTOP_URL) }
        b.key.setOnClickListener { reconnect() }

        if (savedInstanceState == null) b.web.loadUrl(VTOP_URL)
    }

    private fun syncCurrentPage() {
        snack(getString(R.string.syncing))
        b.web.evaluateJavascript(captureJs) { raw ->
            val payload = unwrap(raw)
            if (payload == null || !payload.contains("\"tables\"") || payload.contains("\"tables\":[]")) {
                snack(getString(R.string.nothing_found))
                return@evaluateJavascript
            }
            post(payload)
        }
    }

    /** evaluateJavascript returns the JS value JSON-encoded; our script returns a JSON string, so decode once. */
    private fun unwrap(raw: String?): String? {
        if (raw == null || raw == "null") return null
        return try {
            JSONTokener(raw).nextValue() as? String
        } catch (e: Exception) {
            null
        }
    }

    private fun post(payload: String) {
        val base = Store.base(this)
        val token = Store.token(this)
        io.execute {
            val result = try {
                val conn = (URL("$base/vtop/receive/token/").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 20000
                    readTimeout = 30000
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json")
                    setRequestProperty("X-Sanctum-Token", token)
                }
                conn.outputStream.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
                val code = conn.responseCode
                val body = (if (code in 200..299) conn.inputStream else conn.errorStream)
                    ?.bufferedReader()?.use(BufferedReader::readText) ?: ""
                readMessage(code, body)
            } catch (e: Exception) {
                "Could not reach Sanctum. Check your connection and the address. (${e.message})"
            }
            runOnUiThread { snack(result) }
        }
    }

    private fun readMessage(code: Int, body: String): String {
        return try {
            val j = JSONObject(body)
            if (j.optBoolean("ok")) j.optString("message", "Imported.")
            else j.optString("error", "Sanctum refused the import (HTTP $code).")
        } catch (e: Exception) {
            if (code == 401) "Your import key is not valid. Create a new one in Sanctum and reconnect."
            else "Sanctum returned HTTP $code."
        }
    }

    private fun reconnect() {
        AlertDialog.Builder(this)
            .setTitle(R.string.settings)
            .setMessage("Disconnect this device from your Sanctum account? You will paste a new import key.")
            .setPositiveButton("Disconnect") { _, _ ->
                Store.clear(this)
                startActivity(Intent(this, SetupActivity::class.java))
                finish()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun snack(msg: String) {
        Snackbar.make(b.root, msg, Snackbar.LENGTH_LONG).show()
    }

    override fun onBackPressed() {
        if (b.web.canGoBack()) b.web.goBack() else super.onBackPressed()
    }
}
