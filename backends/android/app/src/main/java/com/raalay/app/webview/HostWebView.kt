// HostWebView.kt — WebView settings buat Chromium 53 (Android 7) +
// WebView modern, load satu frontend yang sama
package com.raalay.app.webview

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient

object HostWebView {

    private const val REQUEST_FILES = 41
    private var pending: ValueCallback<Array<Uri>>? = null

    // dipanggil MainActivity.onActivityResult; callback WAJIB dijawab (null = batal),
    // kalau nggak, <input type="file"> macet sampai halaman di-reload
    fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != REQUEST_FILES) return
        var uris: Array<Uri>? = null
        if (resultCode == Activity.RESULT_OK && data != null) {
            val clip = data.clipData
            val single = data.data
            if (clip != null) {
                uris = Array(clip.itemCount) { clip.getItemAt(it).uri }
            } else if (single != null) {
                uris = arrayOf(single)
            }
        }
        pending?.onReceiveValue(uris)
        pending = null
    }

    @SuppressLint("SetJavaScriptEnabled")
    fun load(activity: Activity, webView: WebView, url: String) {
        webView.settings.apply {
            javaScriptEnabled = true                    // frontend butuh JS
            domStorageEnabled = true                    // sessionStorage token (docs §4.2)
            allowFileAccess = false                     // frontend di-serve via HTTP lokal
            allowContentAccess = true                  // file dari pemilih file (content://)
            loadWithOverviewMode = true
            useWideViewPort = true
            // media playback (video preview) tanpa gesture
            mediaPlaybackRequiresUserGesture = false
        }
        webView.webViewClient = WebViewClient()
        // WebView nggak punya pemilih file bawaan: tanpa ini tombol unggah diam
        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                view: WebView,
                callback: ValueCallback<Array<Uri>>,
                params: FileChooserParams,
            ): Boolean {
                pending?.onReceiveValue(null)
                pending = callback
                val intent = Intent(Intent.ACTION_GET_CONTENT)
                    .addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("*/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE,
                        params.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
                return try {
                    activity.startActivityForResult(intent, REQUEST_FILES)
                    true
                } catch (e: ActivityNotFoundException) {
                    pending = null
                    false
                }
            }
        }
        webView.loadUrl(url)
    }
}
