// RaalayServer.kt — NanoHTTPD/NanoWSD server: assets frontend + /api/* + /ws
// (kontrak api-contract.md; backend paralel Python/Rust)
package com.raalay.app.server

import android.content.res.AssetManager
import fi.iki.elonen.NanoHTTPD
import fi.iki.elonen.NanoWSD
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream

class RaalayServer(
    port: Int,
    private val assets: AssetManager,
    private val auth: AuthManager,
    private val files: FileHandler,
    private val api: ApiHandler,
    private val hub: WsHandler.Hub,
    private val hostIpProvider: () -> String,
    private val onPortBound: (Int) -> Unit,
) : NanoWSD(port) {

    private val maxUpload = Constants.i64("max_upload_bytes")

    override fun openWebSocket(session: IHTTPSession): WebSocket {
        return WsHandler.RaalayWebSocket(session, hub, auth)
    }

    // NanoWSD.isWebsocketHandshake private -> cek header manual
    private fun isWsHandshake(session: IHTTPSession): Boolean {
        val upgrade = (session.headers["upgrade"] ?: "").lowercase()
        return upgrade == "websocket" && session.headers.containsKey("sec-websocket-key")
    }

    override fun serve(session: IHTTPSession): Response {
        val uri = session.uri ?: "/"
        // --- WebSocket handshake (kontrak §4) ---
        if (uri == "/ws" && isWsHandshake(session)) {
            val token = session.parameters["token"]?.firstOrNull()
            if (auth.validate(token) == null) {
                // token invalid -> 401 sebelum upgrade (kontrak §4.3)
                return errResponse(401, "AUTH_REQUIRED", "Token hilang atau kadaluarsa")
            }
            return super.serve(session)  // upgrade NanoWSD
        }

        // --- normal HTTP ---
        val method = session.method.name
        return try {
            if (method == "OPTIONS") {
                // preflight -> 204 + CORS (kontrak §5.7)
                emptyResponse(204)
            } else if (uri.startsWith("/api/")) {
                routeApi(session, method, uri)
            } else {
                serveAsset(uri)
            }
        } catch (e: ApiHandler.ApiError) {
            errResponse(e.status, e.code, e.message)
        } catch (e: AuthManager.AuthError) {
            errResponse(e.status, e.code, e.message)
        } catch (e: FileHandler.FilesError) {
            errResponse(e.status, e.code, e.message)
        } catch (e: Exception) {
            // jangan bocorin stack trace ke guest (docs ideas §8)
            errResponse(500, "INTERNAL", "Error server nggak terduga")
        }
    }

    // ---- API routing ----
    private fun routeApi(session: IHTTPSession, method: String, uri: String): Response {
        val params: Map<String, List<String>> = session.parameters ?: emptyMap()
        val headers: Map<String, String> = session.headers ?: emptyMap()
        val clientIp = try {
            session.remoteIpAddress ?: "0.0.0.0"
        } catch (e: Exception) {
            "0.0.0.0"
        }

        var multipart: MultipartParts? = null
        val body: ByteArray

        val contentType = headers.entries
            .firstOrNull { it.key.equals("Content-Type", ignoreCase = true) }?.value ?: ""

        if (contentType.startsWith("multipart/form-data") && method == "POST") {
            // upload: stream parsing langsung ke tmp file (file besar nggak makan RAM)
            multipart = parseMultipartStreaming(session, contentType)
            body = ByteArray(0)
        } else if (method == "POST" || method == "PUT" || method == "DELETE") {
            body = readBody(session)
        } else {
            body = ByteArray(0)
        }

        val resp = api.dispatch(method, uri, headers, params, body, clientIp, multipart)
        return wrap(resp)
    }

    // ---- baca body utk JSON (dengan cap biar nggak OOM) ----
    private fun readBody(session: IHTTPSession): ByteArray {
        val len = session.headers["content-length"]?.toLongOrNull() ?: 0
        if (len > (1 shl 22)) throw ApiHandler.ApiError(413, "TOO_LARGE", "Body kegedean")
        val out = ByteArrayOutputStream()
        val buf = ByteArray(8192)
        var remaining = len
        val input = session.inputStream
        while (remaining > 0) {
            val want = minOf(buf.size.toLong(), remaining).toInt()
            val n = input.read(buf, 0, want)
            if (n < 0) break
            out.write(buf, 0, n)
            remaining -= n
        }
        return out.toByteArray()
    }

    // ---- multipart streaming parser (kontrak §3.4; partial dibuang) ----
    private fun parseMultipartStreaming(session: IHTTPSession, contentType: String): MultipartParts {
        val boundary = Regex("boundary=\"?([^\";]+)\"?").find(contentType)?.groupValues?.get(1)
            ?: throw ApiHandler.ApiError(400, "INVALID_BODY", "Boundary multipart nggak ada")
        val parts = MultipartParts()
        val input = session.inputStream
        val delimiter = "\r\n--$boundary".toByteArray(Charsets.ISO_8859_1)
        val first = "--$boundary".toByteArray(Charsets.ISO_8859_1)
        var buf = ByteArray(0)
        var writtenTotal = 0L

        // jangan baca melewati Content-Length: socket keep-alive bakal nge-block
        var remaining = session.headers["content-length"]?.toLongOrNull() ?: Long.MAX_VALUE
        fun readMore(): Boolean {
            if (remaining <= 0) return false
            val chunk = ByteArray(65536)
            val n = input.read(chunk, 0, minOf(chunk.size.toLong(), remaining).toInt())
            if (n < 0) return false
            remaining -= n
            buf += chunk.copyOf(n)
            return true
        }

        fun findDelim(): Int = indexOf(buf, delimiter)

        fun takeHead(until: Int): ByteArray {
            val head = buf.copyOf(until)
            buf = buf.copyOfRange(until + delimiter.size, buf.size)
            return head
        }

        // preamble: baca sampai boundary pertama
        while (true) {
            val eol = indexOf(buf, "\r\n".toByteArray())
            if (eol < 0) {
                if (!readMore()) throw ApiHandler.ApiError(400, "INVALID_BODY", "Multipart rusak (eof)")
                continue
            }
            val line = buf.copyOf(eol)
            buf = buf.copyOfRange(eol + 2, buf.size)
            if (line.contentEquals(first)) break
        }

        var currentFileOut: java.io.OutputStream? = null

        fun closeCurrentFile() {
            try {
                currentFileOut?.flush()
                currentFileOut?.close()
            } catch (e: Exception) {
                // udah tutup
            }
            currentFileOut = null
        }

        fun fail(msg: String, status: Int = 400, code: String = "INVALID_BODY"): Nothing {
            closeCurrentFile()
            parts.fileTmp?.delete()
            throw ApiHandler.ApiError(status, code, msg)
        }

        try {
        while (true) {
            // headers part
            var headerBytes = ByteArray(0)
            while (true) {
                val idx = indexOf(buf, "\r\n\r\n".toByteArray())
                if (idx >= 0) {
                    headerBytes = buf.copyOf(idx)
                    buf = buf.copyOfRange(idx + 4, buf.size)
                    break
                }
                if (!readMore()) fail("Multipart rusak (headers)")
            }
            val headers = String(headerBytes, Charsets.UTF_8)
            val name = Regex("name=\"([^\"]*)\"").find(headers)?.groupValues?.get(1) ?: ""
            val filename = Regex("filename=\"([^\"]*)\"").find(headers)?.groupValues?.get(1)

            if (filename != null) {
                // part file -> tmp
                val tmp = File.createTempFile("raalay-upload-", ".tmp", files.root)
                parts.fileName = filename
                parts.fileTmp = tmp
                currentFileOut = tmp.outputStream()
                writtenTotal = 0
            }

            // data sampai delimiter
            while (true) {
                val idx = findDelim()
                if (idx >= 0) {
                    val data = buf.copyOf(idx)
                    buf = buf.copyOfRange(idx + delimiter.size, buf.size)
                    if (currentFileOut != null) {
                        currentFileOut!!.write(data)
                        writtenTotal += data.size
                        if (writtenTotal > maxUpload) {
                            fail("Kelebihan max_upload_bytes", 413, "TOO_LARGE")
                        }
                    } else if (name == "path") {
                        parts.fieldPath = String(data, Charsets.UTF_8)
                    } else if (name == "name") {
                        parts.fieldName = String(data, Charsets.UTF_8)
                    } else if (name == "overwrite") {
                        parts.overwrite = String(data, Charsets.UTF_8) in listOf("true", "1")
                    }
                    closeCurrentFile()
                    break
                }
                // emit aman: sisain tail seukuran delimiter buat deteksi lintas-chunk
                val keep = delimiter.size - 1
                if (buf.size > keep) {
                    val emit = buf.size - keep
                    if (currentFileOut != null) {
                        currentFileOut!!.write(buf, 0, emit)
                        writtenTotal += emit
                        if (writtenTotal > maxUpload) {
                            fail("Kelebihan max_upload_bytes", 413, "TOO_LARGE")
                        }
                    }
                    buf = buf.copyOfRange(emit, buf.size)
                }
                if (!readMore()) fail("Multipart kepotong")
            }

            // setelah delimiter: "--" = closing, "\r\n" = part berikut
            while (buf.size < 2 && readMore()) { /* tunggu 2 byte */ }
            if (indexOf(buf, "--".toByteArray()) == 0) {
                // habiskan sisa body biar koneksi keep-alive tetap bersih
                while (readMore()) buf = ByteArray(0)
                break
            }
            if (indexOf(buf, "\r\n".toByteArray()) == 0) {
                buf = buf.copyOfRange(2, buf.size)
            } else {
                closeCurrentFile()
                fail("Multipart rusak (delimiter)")
            }
        }
        } catch (e: Exception) {
            closeCurrentFile()
            parts.fileTmp?.delete()
            throw e
        }
        return parts
    }

    private fun indexOf(hay: ByteArray, needle: ByteArray): Int {
        if (needle.isEmpty() || hay.size < needle.size) return -1
        outer@ for (i in 0..hay.size - needle.size) {
            for (j in needle.indices) {
                if (hay[i + j] != needle[j]) continue@outer
            }
            return i
        }
        return -1
    }

    // ---- frontend statis dari assets (path safety) ----
    private fun serveAsset(rawPath: String): Response {
        var rel = rawPath.trimStart('/')
        if (rel.isEmpty() || rel.endsWith("/")) rel += "index.html"
        // normpath manual: buang "..", ".", tolak traversal
        val segs = rel.split('/').filter { it.isNotEmpty() && it != "." }
        if (segs.isEmpty()) {
            return assetResponse("index.html")
        }
        if (segs.any { it == ".." }) {
            return errResponse(400, "INVALID_PATH", "Path nggak valid")
        }
        val clean = segs.joinToString("/")
        return try {
            assetResponse(clean)
        } catch (e: Exception) {
            // SPA-ish: ?qr= & ?host_token= tetap ke index.html
            try {
                assetResponse("index.html")
            } catch (e2: Exception) {
                errResponse(404, "NOT_FOUND", "Frontend nggak ada")
            }
        }
    }

    private fun mimeForAsset(name: String): String {
        val lower = name.lowercase()
        return when {
            lower.endsWith(".html") || lower.endsWith(".htm") -> "text/html; charset=utf-8"
            lower.endsWith(".css") -> "text/css; charset=utf-8"
            lower.endsWith(".js") -> "application/javascript"
            lower.endsWith(".json") || lower.endsWith(".webmanifest") -> "application/json"
            lower.endsWith(".svg") -> "image/svg+xml"
            lower.endsWith(".png") -> "image/png"
            lower.endsWith(".ico") -> "image/x-icon"
            else -> "application/octet-stream"
        }
    }

    private fun assetResponse(rel: String): Response {
        val input = assets.open(rel)  // assets nggak bisa keluar root by design
        val mime = mimeForAsset(rel)
        val length = try {
            input.available().toLong()
        } catch (e: Exception) {
            -1L
        }
        val resp = if (length >= 0) {
            newFixedLengthResponse(Response.Status.OK, mime, input, length)
        } else {
            newChunkedResponse(Response.Status.OK, mime, input)
        }
        addCors(resp)
        return resp
    }

    // ---- response helpers ----
    private fun addCors(resp: Response) {
        // kontrak §5.7
        resp.addHeader("Access-Control-Allow-Origin", Constants.cors("allow_origin"))
        resp.addHeader("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        resp.addHeader("Access-Control-Allow-Headers", "Authorization, Content-Type")
        resp.addHeader("Access-Control-Max-Age", "600")
    }

    private fun emptyResponse(status: Int): Response {
        val resp = newFixedLengthResponse(statusFor(status), "text/plain", "")
        addCors(resp)
        return resp
    }

    private fun errResponse(status: Int, code: String, message: String?): Response {
        val body = JSONObject()
            .put("error", JSONObject().put("code", code).put("message", message))
            .toString()
        val resp = newFixedLengthResponse(statusFor(status), "application/json; charset=utf-8", body)
        addCors(resp)
        return resp
    }

    private fun wrap(resp: ApiHandler.Resp): Response {
        val status = statusFor(resp.status)
        val nanoResp = if (resp.inputStream != null) {
            // streaming download (dengan Range, kontrak §3.3)
            newFixedLengthResponse(status, resp.mime, resp.inputStream, resp.contentLengthOverride)
        } else if (resp.status == 204) {
            newFixedLengthResponse(status, resp.mime, "")
        } else {
            // kirim byte apa adanya; lewat String bikin UTF-8 ter-encode dua kali
            newFixedLengthResponse(status, resp.mime,
                java.io.ByteArrayInputStream(resp.body), resp.body.size.toLong())
        }
        for ((k, v) in resp.headers) nanoResp.addHeader(k, v)
        addCors(nanoResp)
        return nanoResp
    }

    // mapping status manual biar nggak tergantung enum lookup
    private fun statusFor(code: Int): Response.Status = when (code) {
        200 -> Response.Status.OK
        201 -> Response.Status.CREATED
        204 -> Response.Status.NO_CONTENT
        206 -> Response.Status.PARTIAL_CONTENT
        400 -> Response.Status.BAD_REQUEST
        401 -> Response.Status.UNAUTHORIZED
        403 -> Response.Status.FORBIDDEN
        404 -> Response.Status.NOT_FOUND
        405 -> Response.Status.METHOD_NOT_ALLOWED
        409 -> Response.Status.CONFLICT
        413 -> Response.Status.PAYLOAD_TOO_LARGE
        416 -> Response.Status.RANGE_NOT_SATISFIABLE
        429 -> Response.Status.TOO_MANY_REQUESTS
        501 -> Response.Status.NOT_IMPLEMENTED
        else -> Response.Status.INTERNAL_ERROR
    }

    override fun stop() {
        hub.shutdownAll()
        super.stop()
    }

    companion object {
        fun findFreePort(preferred: Int): Int {
            // kontrak §1.1: preferred kepakai -> cari kosong 8080-8180
            val lo = Constants.i64("port_range_min").toInt()
            val hi = Constants.i64("port_range_max").toInt()
            val candidates = listOf(preferred) + (lo..hi).filter { it != preferred }
            for (port in candidates) {
                try {
                    java.net.ServerSocket(port).use { return port }
                } catch (e: Exception) {
                    continue
                }
            }
            throw IllegalStateException("Nggak ada port kosong di $lo-$hi")
        }

        fun detectHostIp(): String {
            // UDP connect trick (tanpa kirim paket); fallback loopback
            try {
                val s = java.net.DatagramSocket()
                s.use {
                    it.connect(java.net.InetAddress.getByName("10.255.255.255"), 1)
                    val ip = it.localAddress.hostAddress ?: return@use
                    if (!ip.startsWith("127.")) return ip
                }
            } catch (e: Exception) {
                // fallback di bawah
            }
            try {
                val en = java.net.NetworkInterface.getNetworkInterfaces()
                while (en.hasMoreElements()) {
                    val n = en.nextElement()
                    val addrs = n.inetAddresses
                    while (addrs.hasMoreElements()) {
                        val a = addrs.nextElement()
                        if (!a.isLoopbackAddress && a is java.net.Inet4Address) {
                            return a.hostAddress ?: "127.0.0.1"
                        }
                    }
                }
            } catch (e: Exception) {
                // kosong
            }
            return "127.0.0.1"
        }
    }
}
