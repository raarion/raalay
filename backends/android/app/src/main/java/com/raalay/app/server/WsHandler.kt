// WsHandler.kt — WebSocket hub + klien (kontrak §4) di atas NanoWSD
package com.raalay.app.server

import fi.iki.elonen.NanoWSD
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArraySet

class WsHandler(private val auth: AuthManager) {

    // Hub: registry klien aktif + broadcast file.changed (kontrak §4.1)
    class Hub {
        private val clients = CopyOnWriteArraySet<RaalayWebSocket>()

        fun register(ws: RaalayWebSocket) {
            clients.add(ws)
        }

        fun unregister(ws: RaalayWebSocket) {
            clients.remove(ws)
        }

        fun broadcast(event: String, data: JSONObject) {
            val frame = JSONObject().put("event", event).put("data", data).toString()
            for (ws in clients) {
                try {
                    ws.sendText(frame)
                } catch (e: Exception) {
                    clients.remove(ws)
                }
            }
        }

        fun shutdownAll() {
            // kontrak §4.3: shutdown -> close code 1001 (GoingAway)
            for (ws in clients) {
                try {
                    ws.close(
                        NanoWSD.WebSocketFrame.CloseCode.GoingAway,
                        "server shutdown",
                        false,
                    )
                } catch (e: Exception) {
                    // udah tutup
                }
            }
            clients.clear()
        }
    }

    companion object {
        const val CODE_INVALID_TOKEN = 4401  // kontrak §4.3
        const val CODE_SHUTDOWN = 1001
    }

    // RaalayWebSocket: satu koneksi (dibikin NanoWSD pas handshake /ws)
    class RaalayWebSocket internal constructor(
        handshake: fi.iki.elonen.NanoHTTPD.IHTTPSession,
        private val hub: Hub,
        private val auth: AuthManager,
    ) : NanoWSD.WebSocket(handshake) {

        init {
            hub.register(this)
        }

        fun sendText(text: String) {
            send(text)
        }

        override fun onOpen() {
            // token dicek pas handshake RaalayServer; di sini udah valid
        }

        override fun onClose(
            code: NanoWSD.WebSocketFrame.CloseCode?,
            reason: String?,
            initiatedByRemote: Boolean,
        ) {
            hub.unregister(this)
        }

        override fun onMessage(message: fi.iki.elonen.NanoWSD.WebSocketFrame) {
            // frame teks JSON, satu pesan per frame (kontrak §4)
            if (message.getOpCode() != NanoWSD.WebSocketFrame.OpCode.Text) return
            val text = String(message.getBinaryPayload() ?: return, Charsets.UTF_8)
            val obj = try {
                JSONObject(text)
            } catch (e: Exception) {
                return
            }
            if (obj.optString("action") == "ping") {
                // ping -> pong (kontrak §4.2)
                sendText(JSONObject().put("event", "pong").toString())
            }
            // action lain (subscribe dll): diabaikan, broadcast semua
        }

        override fun onException(exception: IOException) {
            hub.unregister(this)
        }

        override fun onPong(frame: NanoWSD.WebSocketFrame?) {
            // pong dari client: diabaikan
        }
    }
}
