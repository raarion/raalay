// HostWebView.kt — WebView settings buat Chromium 53 (Android 7) +
// WebView modern, load satu frontend yang sama
package com.raalay.app.webview

import android.annotation.SuppressLint
import android.app.Activity
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient

object HostWebView {

    @SuppressLint("SetJavaScriptEnabled")
    fun load(activity: Activity, webView: WebView, url: String) {
        webView.settings.apply {
            javaScriptEnabled = true                    // frontend butuh JS
            domStorageEnabled = true                    // sessionStorage token (docs §4.2)
            allowFileAccess = false                     // frontend di-serve via HTTP lokal
            allowContentAccess = false
            loadWithOverviewMode = true
            useWideViewPort = true
            // media playback (video preview) tanpa gesture
            mediaPlaybackRequiresUserGesture = false
        }
        webView.webViewClient = WebViewClient()
        webView.webChromeClient = WebChromeClient()
        webView.loadUrl(url)
    }
}
