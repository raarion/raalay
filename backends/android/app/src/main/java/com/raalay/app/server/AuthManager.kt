// AuthManager.kt — token store, rate limit, QR pairing (kontrak §2.3-§2.7, §5.2-§5.4)
package com.raalay.app.server

import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.security.SecureRandom
import java.util.concurrent.ConcurrentHashMap
import kotlin.math.abs

class AuthManager(val password: String) {

    data class Session(val role: String, val username: String, val expiresAt: Long)

    private data class QrEntry(val expiresAt: Long, var used: Boolean)

    private val tokens = ConcurrentHashMap<String, Session>()
    private val qrCodes = ConcurrentHashMap<String, QrEntry>()
    private val fails = ConcurrentHashMap<String, MutableList<Long>>()
    private val rng = SecureRandom()

    // TTL dari constants.json (aturan #5: nggak boleh hardcode)
    private val tokenTtl: Long = Constants.i64("token_ttl_seconds")
    private val hostTtl: Long = Constants.i64("host_token_ttl_seconds")
    private val qrTtl: Long = Constants.i64("qr_code_ttl_seconds")
    private val qrPrefix: String = Constants.str("qr_code_prefix")
    private val rlMax: Int = Constants.i64("login_rate_limit_attempts").toInt()
    private val rlWindow: Long = Constants.i64("login_rate_limit_window_seconds")

    fun now(): Long = System.currentTimeMillis() / 1000

    // token: >= 32 byte CSPRNG -> base64url (kontrak §5.2; SecureRandom per §1.3)
    private fun newToken(): String {
        val bytes = ByteArray(32)
        rng.nextBytes(bytes)
        // android.util.Base64: java.util.Base64 baru ada di API 26 (crash di Android 7)
        return Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)
    }

    fun issue(role: String, username: String): Pair<String, Long> {
        val ttl = if (role == "host") hostTtl else tokenTtl
        val token = newToken()
        val expires = now() + ttl
        tokens[token] = Session(role, username, expires)
        return token to expires
    }

    fun validate(token: String?): Session? {
        if (token.isNullOrEmpty()) return null
        val sess = tokens[token] ?: return null
        if (sess.expiresAt < now()) {
            tokens.remove(token)  // expiry ditegakkan (kontrak §5.4)
            return null
        }
        return sess
    }

    fun revoke(token: String) {
        tokens.remove(token)
    }

    // rate limit login GAGAL per IP: 5/60s -> RATE_LIMITED (kontrak §5.4)
    @Synchronized
    fun rateLimited(ip: String): Boolean {
        val dq = fails.getOrPut(ip) { mutableListOf() }
        val cut = now() - rlWindow
        dq.removeAll { it < cut }
        return dq.size >= rlMax
    }

    fun recordFail(ip: String) {
        val dq = fails.getOrPut(ip) { mutableListOf() }
        dq.add(now())
    }

    // QR pairing single-use, TTL 10 menit, prefix RL- (kontrak §2.4, docs D5/D11)
    fun qrGenerate(hostIp: String, port: Int): JSONObject {
        val code = qrPrefix + rand6() + "-" + rand6()
        val expires = now() + qrTtl
        qrCodes[code] = QrEntry(expires, false)
        // buang kode kadaluarsa biar map nggak bengkak
        val t = now()
        qrCodes.entries.removeIf { it.value.expiresAt < t }
        return JSONObject()
            .put("qr_code", code)
            .put("qr_url", "http://%s:%d/?qr=%s".format(hostIp, port, code))
            .put("expires_at", expires)
    }

    fun qrExchange(code: String): Pair<Session, String> {
        val entry = qrCodes[code]
            ?: throw AuthError(401, "AUTH_FAILED", "Kode QR nggak dikenal, udah kepakai, atau kadaluarsa")
        synchronized(entry) {
            if (entry.used || entry.expiresAt < now()) {
                throw AuthError(401, "AUTH_FAILED", "Kode QR nggak dikenal, udah kepakai, atau kadaluarsa")
            }
            entry.used = true  // single-use
        }
        val (token, expires) = issue("guest", "guest")
        return Session("guest", "guest", expires) to token
    }

    class AuthError(val status: Int, val code: String, msg: String) : Exception(msg)

    companion object {
        private const val ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        private val RNG = SecureRandom()

        // password host acak 8 karakter (docs ideas §2.3A)
        fun genPassword(): String {
            val chars = CharArray(8)
            for (i in chars.indices) chars[i] = ALPHABET[RNG.nextInt(ALPHABET.length)]
            return String(chars)
        }

        private fun rand6(): String {
            val chars = CharArray(6)
            for (i in chars.indices) chars[i] = ALPHABET[RNG.nextInt(ALPHABET.length)]
            return String(chars)
        }
    }
}

// baca shared/constants.json dari assets (aturan #5)
object Constants {
    private var cached: JSONObject? = null

    fun load(json: String) {
        cached = JSONObject(json)
    }

    private fun obj(): JSONObject =
        cached ?: throw IllegalStateException("constants.json belum di-load (panggil Constants.load di startup)")

    fun str(key: String): String = obj().getString(key)
    fun i64(key: String): Long = obj().getLong(key)
    fun arr(key: String): JSONArray = obj().getJSONArray(key)
    fun cors(key: String): String = obj().getJSONObject("cors").getString(key)
}
