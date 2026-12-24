// MainActivity.kt — shell app: start server + foreground service + WebView
package com.raalay.app

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.util.Log
import com.raalay.app.server.Constants
import com.raalay.app.server.RaalayServer
import com.raalay.app.service.ServerService
import com.raalay.app.webview.HostWebView
import java.io.File

class MainActivity : Activity() {

    private var server: RaalayServer? = null
    private var boundPort: Int = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        // constants.json dari assets (di-share dari root repo, aturan #5)
        try {
            assets.open("constants.json").bufferedReader().use {
                Constants.load(it.readText())
            }
        } catch (e: Exception) {
            Log.e(TAG, "constants.json gagal dibaca dari assets", e)
            throw IllegalStateException("constants.json wajib ada di assets (assets.srcDirs ../../shared)")
        }

        // transfer root: app-private storage (docs ideas §7.1)
        val root = getExternalFilesDir(null)
            ?: filesDir

        val auth = com.raalay.app.server.AuthManager(com.raalay.app.server.AuthManager.genPassword())
        val hub = com.raalay.app.server.WsHandler.Hub()
        val files = com.raalay.app.server.FileHandler(root)
        // root dibikin otomatis saat launch pertama (docs ideas §2.2)
        if (!root.exists()) root.mkdirs()

        val port = RaalayServer.findFreePort(Constants.i64("default_port").toInt())
        val api = com.raalay.app.server.ApiHandler(
            root, auth, files, hub,
            hostIpProvider = { RaalayServer.detectHostIp() },
            portProvider = { boundPort },
        )
        server = RaalayServer(port, assets, auth, files, api, hub, { RaalayServer.detectHostIp() }) {
            boundPort = it
        }
        try {
            server!!.start(SOCKET_READ_TIMEOUT, false)
            boundPort = port
            Log.i(TAG, "RaaLay jalan di port %d, root=%s".format(port, root))
        } catch (e: Exception) {
            Log.e(TAG, "server gagal start", e)
            throw RuntimeException("Server gagal start di port %d".format(port))
        }

        // foreground service biar server tetap hidup saat layar mati (aturan #8, docs D10)
        ServerService.start(this, boundPort)

        // WebView ke server lokal (satu frontend buat semua platform)
        val (token, _) = auth.issue("host", "host")
        val url = "http://127.0.0.1:%d/?host_token=%s".format(boundPort, token)
        HostWebView.load(this, findViewById(R.id.webview), url)

        // password ke-log CUMA di build debug (kontrak §5.9: release nggak boleh ada
        // password/token di log); di release password tetap kelihatan lewat pairing QR host
        val isDebug = (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0
        if (isDebug) {
            Log.i(TAG, "Password guest: ${auth.password}")
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        HostWebView.onActivityResult(requestCode, resultCode, data)
    }

    override fun onDestroy() {
        server?.stop()
        server = null
        // foreground service ikut dimatikan biar nggak ada notifikasi tanpa server
        ServerService.stop(this)
        super.onDestroy()
    }

    companion object {
        private const val TAG = "RaaLay"
        private const val SOCKET_READ_TIMEOUT = 30000
    }
}