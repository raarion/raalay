// ApiHandler.kt — dispatch semua endpoint /api/* (kontrak §2, §3) di NanoHTTPD
package com.raalay.app.server

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.util.UUID

class ApiHandler(
    val root: File,
    val auth: AuthManager,
    val files: FileHandler,
    val wsHub: WsHandler.Hub,
    private val hostIpProvider: () -> String,
    private val portProvider: () -> Int,
) {

    // waktu server start (buat uptime_seconds di /api/health, kontrak §2.1)
    private val startedAtSec = System.currentTimeMillis() / 1000

    class ApiError(val status: Int, val code: String, msg: String) : Exception(msg)

    // Response dgn bytes + headers utk NanoHTTPD
    class Resp(
        val status: Int,
        val mime: String,
        val body: ByteArray,
        val headers: MutableMap<String, String> = mutableMapOf(),
        val inputStream: InputStream? = null,      // streaming download
        val contentLengthOverride: Long = -1,
    )

    private fun ok(value: JSONObject): Resp =
        Resp(200, "application/json; charset=utf-8", value.toString().toByteArray(Charsets.UTF_8))

    private fun ok(value: JSONObject, status: Int): Resp =
        Resp(status, "application/json; charset=utf-8", value.toString().toByteArray(Charsets.UTF_8))

    private fun noContent(): Resp = Resp(204, "text/plain", ByteArray(0))

    private fun err(e: Exception): Resp {
        val (status, code, message) = when (e) {
            is ApiError -> Triple(e.status, e.code, e.message)
            is AuthManager.AuthError -> Triple(e.status, e.code, e.message)
            is FileHandler.FilesError -> Triple(e.status, e.code, e.message)
            else -> Triple(500, "INTERNAL", "Error server nggak terduga")
        }
        val o = JSONObject().put(
            "error",
            JSONObject().put("code", code).put("message", message),
        )
        return Resp(status, "application/json; charset=utf-8", o.toString().toByteArray(Charsets.UTF_8))
    }

    // ---- token ambil dari Bearer header ATAU query (kontrak §1.3) ----
    private fun tokenOf(headers: Map<String, String>, params: Map<String, List<String>>): String? {
        headers.forEach { (k, v) ->
            if (k.equals("Authorization", ignoreCase = true) && v.startsWith("Bearer ")) {
                return v.substring(7).trim()
            }
        }
        return params["token"]?.firstOrNull()
    }

    private fun requireSession(headers: Map<String, String>, params: Map<String, List<String>>): AuthManager.Session {
        val sess = auth.validate(tokenOf(headers, params))
            ?: throw ApiError(401, "AUTH_REQUIRED", "Token hilang atau kadaluarsa")
        return sess
    }

    private fun bodyJson(body: ByteArray): JSONObject {
        if (body.isEmpty()) throw ApiError(400, "INVALID_BODY", "Body JSON kosong")
        if (body.size > (1 shl 22)) throw ApiError(413, "TOO_LARGE", "Body kegedean")
        return try {
            JSONObject(String(body, Charsets.UTF_8))
        } catch (e: Exception) {
            throw ApiError(400, "INVALID_BODY", "JSON rusak")
        }
    }

    private fun infoPayload(port: Int): JSONObject {
        val caps = JSONObject()
            .put("upload", true)
            .put("download", true)
            .put("edit_text", true)
            .put("preview_text", true)
            .put("preview_image", true)
            .put("preview_video", true)
            .put("preview_audio", true)
            .put("preview_pdf", false)  // kontrak §1.6: false di Android 7
            .put("mkdir", true)
            .put("rename", true)
            .put("delete", true)
            .put("qr_pairing", true)
            .put("websocket", true)
            .put("max_upload_bytes", Constants.i64("max_upload_bytes"))
        return JSONObject()
            .put("app", Constants.str("app"))
            .put("version", Constants.str("version"))
            .put("contract_version", Constants.str("contract_version"))
            .put("platform", "android")
            .put("host_name", android.os.Build.MODEL ?: "ANDROID")
            .put("host_ip", hostIpProvider())
            .put("port", port)
            .put("requires_auth", true)
            .put("auth_methods", Constants.arr("auth_methods"))
            .put("capabilities", caps)
            .put("transfer_dir_display", "~/" + Constants.str("transfer_dir_name"))
    }

    // ---- main dispatch; dipanggil RaalayServer.serve() ----
    fun dispatch(
        method: String,
        uri: String,
        headers: Map<String, String>,
        params: Map<String, List<String>>,
        body: ByteArray,
        clientIp: String,
        multipart: MultipartParts?,
    ): Resp {
        return try {
            route(method, uri, headers, params, body, clientIp, multipart)
        } catch (e: Exception) {
            err(e)
        }
    }

    private fun route(
        method: String,
        uri: String,
        headers: Map<String, String>,
        params: Map<String, List<String>>,
        body: ByteArray,
        clientIp: String,
        multipart: MultipartParts?,
    ): Resp {
        // --- publik (tanpa auth, kontrak §1.3) ---
        if (uri == "/api/health" && method == "GET") {
            return ok(
                JSONObject()
                    .put("ok", true)
                    .put("uptime_seconds", System.currentTimeMillis() / 1000 - startedAtSec),
            )
        }
        if (uri == "/api/info" && method == "GET") {
            return ok(infoPayload(portProvider()))
        }
        if (uri == "/api/auth/login" && method == "POST") {
            val data = bodyJson(body)
            if (!data.has("password")) {
                throw ApiError(400, "INVALID_BODY", "Field wajib hilang")
            }
            if (auth.rateLimited(clientIp)) {
                throw ApiError(429, "RATE_LIMITED", "Kebanyakan percobaan. Coba lagi semenit.")
            }
            val username = data.optString("username", "").trim()
            val password = data.optString("password", "")
            // host = login dari loopback (kontrak §2.3); WebView host = loopback
            val role = if (clientIp == "127.0.0.1" || clientIp == "::1") "host" else "guest"
            if (password.isEmpty() || password != auth.password) {
                auth.recordFail(clientIp)
                throw ApiError(401, "AUTH_FAILED", "Username atau password salah")
            }
            val (token, expires) = auth.issue(
                role,
                username.ifEmpty { if (role == "host") "host" else "guest" },
            )
            return ok(JSONObject().put("token", token).put("expires_at", expires).put("role", role))
        }
        if (uri == "/api/auth/qr" && method == "POST") {
            val data = bodyJson(body)
            val code = data.optString("qr_code", "")
            if (code.isEmpty()) throw ApiError(400, "INVALID_BODY", "qr_code wajib ada")
            val (sess, token) = auth.qrExchange(code)
            return ok(
                JSONObject().put("token", token).put("expires_at", sess.expiresAt).put("role", "guest"),
            )
        }

        // --- protected ---
        val sess = requireSession(headers, params)

        if (uri == "/api/auth/qr/generate" && method == "GET") {
            if (sess.role != "host") throw ApiError(403, "FORBIDDEN", "Cuma host yang boleh")
            return ok(auth.qrGenerate(hostIpProvider(), portProvider()))
        }
        if (uri == "/api/auth/logout" && method == "POST") {
            tokenOf(headers, params)?.let { auth.revoke(it) }
            return noContent()
        }
        if (uri == "/api/auth/me" && method == "GET") {
            return ok(
                JSONObject()
                    .put("role", sess.role)
                    .put("username", sess.username)
                    .put("expires_at", sess.expiresAt),
            )
        }

        val p = { key: String -> params[key]?.firstOrNull() ?: "" }

        if (uri == "/api/files" && method == "GET") {
            val includeHidden = p("include_hidden") in listOf("true", "1")
            return ok(files.listDir(p("path"), includeHidden))
        }
        if (uri == "/api/files/download" && method == "GET") {
            return download(p("path"), p("inline") in listOf("1", "true"), headers)
        }
        if (uri == "/api/files/content" && method == "GET") {
            return ok(files.readText(p("path")))
        }
        if (uri == "/api/files/content" && method == "PUT") {
            val data = bodyJson(body)
            val rel = data.optString("path", "")
            if (rel.isEmpty()) throw ApiError(400, "INVALID_BODY", "Field wajib hilang")
            val ims = if (data.has("if_modified_since")) data.getLong("if_modified_since") else null
            val payload = files.writeText(rel, data.optString("content", ""), ims)
            wsHub.broadcast("file.changed", JSONObject().put("path", rel).put("action", "modified"))
            return ok(payload)
        }
        if (uri == "/api/files/upload" && method == "POST") {
            return upload(multipart)
        }
        if (uri == "/api/files" && method == "DELETE") {
            val rel = p("path")
            val recursive = p("recursive") in listOf("true", "1")
            files.delete(rel, recursive)
            wsHub.broadcast("file.changed", JSONObject().put("path", rel).put("action", "deleted"))
            return noContent()
        }
        if (uri == "/api/files/mkdir" && method == "POST") {
            val data = bodyJson(body)
            val rel = data.optString("path", "")
            if (rel.isEmpty()) throw ApiError(400, "INVALID_BODY", "path wajib ada")
            val payload = files.mkdir(rel)
            wsHub.broadcast("file.changed", JSONObject().put("path", rel).put("action", "created"))
            return ok(payload, 201)
        }
        if (uri == "/api/files/rename" && method == "POST") {
            val data = bodyJson(body)
            val from = data.optString("from", "")
            val to = data.optString("to", "")
            if (from.isEmpty() || to.isEmpty()) throw ApiError(400, "INVALID_BODY", "Field wajib hilang")
            val payload = files.rename(from, to)
            wsHub.broadcast("file.changed", JSONObject().put("path", to).put("action", "created"))
            return ok(payload)
        }
        if (uri == "/api/files/stat" && method == "GET") {
            return ok(files.statEntry(p("path")))
        }
        throw ApiError(404, "NOT_FOUND", "Endpoint nggak ada")
    }

    // ---- download streaming dgn Range (kontrak §3.3) ----
    private fun download(rel: String, inline: Boolean, headers: Map<String, String>): Resp {
        val rangeHeader = headers.entries
            .firstOrNull { it.key.equals("Range", ignoreCase = true) }?.value
        val real = files.resolveInRoot(files.normalizeRel(rel))
        if (!real.isFile) throw FileHandler.FilesError(404, "NOT_FOUND", "file nggak ada")
        val total = real.length()
        val name = rel.substringAfterLast('/')
        val mime = files.mimeFor(name)
        val range = try {
            files.parseRange(rangeHeader, total)
        } catch (e: FileHandler.FilesError) {
            if (e.status == 416) {
                // selaras Python/Rust: bare 416 + Content-Range */total (kontrak §3.3)
                val r = Resp(416, "application/json; charset=utf-8", ByteArray(0))
                r.headers["Content-Range"] = "bytes */%d".format(total)
                return r
            }
            throw e
        }
        val start = range?.start ?: 0
        val length = range?.let { it.end - it.start + 1 } ?: total

        val disp = if (inline) "inline" else "attachment"
        val safeName = name.replace("\"", "'").replace("\r", "").replace("\n", "")
        val resp = Resp(
            if (range != null) 206 else 200,
            mime,
            ByteArray(0),
            // Range: mulai dari offset yang diminta, bukan dari awal file
            inputStream = java.io.FileInputStream(real).apply { channel.position(start) },
            contentLengthOverride = length,
        )
        resp.headers["Accept-Ranges"] = "bytes"  // wajib buat seek video/audio
        if (range != null) {
            resp.headers["Content-Range"] = "bytes %d-%d/%d".format(range.start, range.end, total)
        }
        // header HTTP cuma aman ASCII: fallback + filename* (RFC 5987)
        val asciiName = safeName.map { if (it.code in 32..126) it else '_' }.joinToString("")
        val encodedName = java.net.URLEncoder.encode(name, "UTF-8")
            .replace("+", "%20").replace("*", "%2A")
        resp.headers["Content-Disposition"] =
            "$disp; filename=\"$asciiName\"; filename*=UTF-8''$encodedName"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if (mime == "image/svg+xml") {
            // SVG bisa bawa <script>: jangan jalan di origin aplikasi
            resp.headers["Content-Security-Policy"] =
                "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
        }
        return resp
    }

    // ---- upload (kontrak §3.4): part file udah di-stream RaalayServer ke tmp ----
    private fun upload(multipart: MultipartParts?): Resp {
        val mp = multipart ?: throw ApiError(400, "INVALID_BODY", "Wajib multipart/form-data")
        val tmp = mp.fileTmp
            ?: throw ApiError(400, "INVALID_BODY", "Part file wajib ada")
        val max = Constants.i64("max_upload_bytes")
        if (tmp.length() > max) {
            tmp.delete()
            throw ApiError(413, "TOO_LARGE", "Kelebihan max_upload_bytes")
        }
        val payload = try {
            files.finalizeUpload(
                mp.fieldPath ?: "",
                mp.fieldName ?: mp.fileName ?: "file",
                tmp,
                mp.overwrite,
            )
        } finally {
            tmp.delete()  // sukses: udah dipindah; ditolak (409 dll): jangan nyampah
        }
        wsHub.broadcast(
            "file.changed",
            JSONObject().put("path", payload.getString("path")).put("action", "created"),
        )
        return ok(payload, 201)
    }
}

// hasil parse multipart streaming (dibikin RaalayServer)
class MultipartParts(
    var fileName: String? = null,
    var fileTmp: File? = null,
    var fieldPath: String? = null,
    var fieldName: String? = null,
    var overwrite: Boolean = false,
)