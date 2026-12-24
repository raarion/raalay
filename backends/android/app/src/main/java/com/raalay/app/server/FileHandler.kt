// FileHandler.kt — operasi file + path safety getCanonicalFile (kontrak §3, §5.1)
package com.raalay.app.server

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException

class FileHandler(val root: File) {

    class FilesError(val status: Int, val code: String, message: String) : Exception(message)

    // ---- path safety (aturan #6: dosa besar) ----

    // Normalisasi path relatif kontrak §3.1
    fun normalizeRel(raw: String?): String {
        if (raw == null) throw FilesError(400, "INVALID_PATH", "path hilang")
        if (raw.contains('\\')) throw FilesError(400, "INVALID_PATH", "backslash nggak boleh")
        if (raw.any { it.code < 32 }) throw FilesError(400, "INVALID_PATH", "karakter kontrol")
        if (raw.startsWith("/")) throw FilesError(400, "INVALID_PATH", "leading slash")
        val segs = raw.split('/').filter { it.isNotEmpty() && it != "." }
        if (segs.any { it == ".." }) throw FilesError(400, "INVALID_PATH", "segmen ..")
        if (segs.any { it.toByteArray(Charsets.UTF_8).size > 255 })
            throw FilesError(400, "INVALID_PATH", "segmen > 255 byte")
        return segs.joinToString("/")
    }

    // Resolve + realpath prefix check (kontrak §5.1: File.getCanonicalPath)
    @Throws(IOException::class)
    fun resolveInRoot(rel: String): File {
        val rootCanon = root.canonicalFile
        if (rel.isEmpty()) return rootCanon
        val candidate = File(rootCanon, rel)
        val real = candidate.canonicalFile
        val rootPath = rootCanon.canonicalPath + File.separator
        if (real.canonicalPath != rootCanon.canonicalPath &&
            !real.canonicalPath.startsWith(rootPath)
        ) {
            throw FilesError(400, "INVALID_PATH", "keluar transfer root")
        }
        return real
    }

    // Resolve utk path yang belum ada (mkdir nested): ancestor terdalam dicek
    @Throws(IOException::class)
    fun resolveDeep(rel: String): File {
        val rootCanon = root.canonicalFile
        if (rel.isEmpty()) return rootCanon
        var cur: File = rootCanon
        for (seg in rel.split('/')) {
            if (seg.isEmpty()) continue
            val next = File(cur, seg)
            cur = if (next.exists()) {
                val real = next.canonicalFile
                checkPrefix(rootCanon, real)
                real
            } else {
                checkPrefix(rootCanon, cur.canonicalFile)
                next  // belum ada; parent udah tervalidasi
            }
        }
        return cur
    }

    private fun checkPrefix(rootCanon: File, real: File) {
        val rootPath = rootCanon.canonicalPath + File.separator
        if (real.canonicalPath != rootCanon.canonicalPath &&
            !real.canonicalPath.startsWith(rootPath)
        ) {
            throw FilesError(400, "INVALID_PATH", "keluar transfer root")
        }
    }

    // ---- kind & mime ----
    fun fileKind(name: String): String {
        if (!name.contains('.')) return "other"
        val ext = name.substringAfterLast('.').lowercase()
        return when (ext) {
            "txt", "md", "json", "csv", "log", "xml", "yml", "yaml", "js", "css",
            "py", "html", "ini", "conf", "sh", "toml", "rs", "kt" -> "text"
            "png", "jpg", "jpeg", "gif", "webp", "bmp", "svg", "ico" -> "image"
            "mp4", "webm", "mkv", "mov", "avi" -> "video"
            "mp3", "wav", "ogg", "flac", "m4a" -> "audio"
            "pdf" -> "pdf"
            "zip", "tar", "gz", "tgz", "bz2", "xz", "rar", "7z" -> "archive"
            else -> "other"
        }
    }

    fun mimeFor(name: String): String {
        val lower = name.lowercase()
        if (lower.endsWith(".html") || lower.endsWith(".htm")) return "text/plain; charset=utf-8"
        if (lower.endsWith(".svg")) return "image/svg+xml"
        if (lower.endsWith(".json")) return "application/json"
        if (lower.endsWith(".webm")) return "video/webm"
        if (lower.endsWith(".mp4")) return "video/mp4"
        if (lower.endsWith(".webp")) return "image/webp"
        if (lower.endsWith(".pdf")) return "application/pdf"
        if (lower.endsWith(".png")) return "image/png"
        if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg"
        if (lower.endsWith(".gif")) return "image/gif"
        if (lower.endsWith(".mp3")) return "audio/mpeg"
        if (lower.endsWith(".wav")) return "audio/wav"
        if (fileKind(name) == "text") return "text/plain; charset=utf-8"
        return "application/octet-stream"
    }

    // ---- entry payload ----
    fun entryPayload(rel: String, real: File): JSONObject {
        val name = rel.substringAfterLast('/')
        val isDir = real.isDirectory
        val o = JSONObject()
        o.put("name", name)
        o.put("path", rel)
        o.put("type", if (isDir) "directory" else "file")
        o.put("size", if (isDir) JSONObject.NULL else real.length())
        o.put("modified_at", real.lastModified() / 1000)
        o.put("readable", real.canRead())
        o.put("writable", real.canWrite())
        if (!isDir) o.put("kind", fileKind(name))
        return o
    }

    // ---- listing (kontrak §3.2) ----
    fun listDir(rawRel: String, includeHidden: Boolean): JSONObject {
        val rel = normalizeRel(rawRel)
        val real = resolveInRoot(rel)
        if (!real.isDirectory) throw FilesError(404, "NOT_FOUND", "direktori nggak ada")
        val entries = JSONArray()
        val children = (real.listFiles()?.toList() ?: emptyList()).sortedBy { it.name.lowercase() }
        for (child in children) {
            val name = child.name
            if (name.startsWith(".") && !includeHidden) continue  // dotfile hidden (kontrak §3.1)
            val childRel = if (rel.isEmpty()) name else "$rel/$name"
            // symlink keluar root -> skip (kontrak §5.5)
            try {
                val resolved = resolveInRoot(childRel)
                entries.put(entryPayload(childRel, resolved))
            } catch (e: Exception) {
                continue
            }
        }
        return JSONObject().put("path", rel).put("entries", entries)
    }

    fun statEntry(rawRel: String): JSONObject {
        val rel = normalizeRel(rawRel)
        val real = resolveInRoot(rel)
        if (!real.exists()) throw FilesError(404, "NOT_FOUND", "nggak ada")
        return entryPayload(rel, real)
    }

    // ---- range (kontrak §3.3) ----
    class RangeSpec(val start: Long, val end: Long)

    fun parseRange(header: String?, total: Long): RangeSpec? {
        if (header == null) return null
        if (!header.trim().startsWith("bytes=")) return null
        val spec = header.trim().removePrefix("bytes=").split(",").first().trim()
        val dash = spec.indexOf('-')
        if (dash < 0) return null
        val a = spec.substring(0, dash).trim()
        val b = spec.substring(dash + 1).trim()
        return try {
            if (a.isEmpty()) {
                // bytes=-N -> N byte terakhir
                val n = b.toLong()
                if (n <= 0 || total == 0L) throw FilesError(416, "INVALID_BODY", "range nggak bisa dipenuhi")
                RangeSpec((total - n).coerceAtLeast(0), total - 1)
            } else {
                val start = a.toLong()
                val end = if (b.isEmpty()) total - 1 else minOf(b.toLong(), total - 1)
                if (start > end || start >= total)
                    throw FilesError(416, "INVALID_BODY", "range nggak bisa dipenuhi")
                RangeSpec(start, end)
            }
        } catch (e: NumberFormatException) {
            null
        } catch (e: FilesError) {
            throw e
        }
    }

    // ---- text (kontrak §3.5, §3.6) ----
    fun readText(rawRel: String): JSONObject {
        val rel = normalizeRel(rawRel)
        val real = resolveInRoot(rel)
        if (!real.isFile) throw FilesError(404, "NOT_FOUND", "file nggak ada")
        val size = real.length()
        if (size > Constants.i64("max_text_edit_bytes"))
            throw FilesError(413, "TOO_LARGE", "file > 2 MiB")
        val bytes = real.readBytes()
        val text = try {
            // String() diam-diam mengganti byte rusak; decoder ini melempar error
            Charsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(bytes)).toString()
        } catch (e: Exception) {
            throw FilesError(400, "INVALID_BODY", "file bukan teks UTF-8 yang valid")
        }
        return JSONObject()
            .put("path", rel)
            .put("content", text)
            .put("encoding", "utf-8")
            .put("size", size)
            .put("modified_at", real.lastModified() / 1000)
    }

    fun writeText(rawRel: String, content: String, ifModifiedSince: Long?): JSONObject {
        val rel = normalizeRel(rawRel)
        val real = resolveInRoot(rel)
        if (!real.isFile) throw FilesError(404, "NOT_FOUND", "file harus udah ada")
        val data = content.toByteArray(Charsets.UTF_8)
        if (data.size > Constants.i64("max_text_edit_bytes"))
            throw FilesError(413, "TOO_LARGE", "konten > 2 MiB")
        val mtime = real.lastModified() / 1000
        if (ifModifiedSince != null && ifModifiedSince != mtime)
            throw FilesError(409, "CONFLICT", "file berubah sejak dibaca")
        real.writeBytes(data)
        return JSONObject()
            .put("path", rel)
            .put("size", data.size)
            .put("modified_at", real.lastModified() / 1000)
    }

    // ---- mutasi ----
    fun delete(rawRel: String, recursive: Boolean) {
        val rel = normalizeRel(rawRel)
        if (rel.isEmpty()) throw FilesError(400, "INVALID_PATH", "nggak boleh hapus transfer root")
        val real = resolveInRoot(rel)
        if (!real.exists()) throw FilesError(404, "NOT_FOUND", "nggak ada")
        if (real.isDirectory) {
            if (!recursive) {
                val hasChildren = real.listFiles()?.isNotEmpty() == true
                if (hasChildren) throw FilesError(409, "CONFLICT", "direktori nggak kosong")
                throw FilesError(400, "INVALID_BODY", "hapus dir wajib recursive=true")
            }
            real.deleteRecursively()
        } else {
            real.delete()
        }
    }

    fun mkdir(rawRel: String): JSONObject {
        val rel = normalizeRel(rawRel)
        if (rel.isEmpty()) throw FilesError(400, "INVALID_PATH", "path kosong")
        val real = resolveDeep(rel)
        if (real.exists()) throw FilesError(409, "CONFLICT", "udah ada")
        if (!real.mkdirs()) throw FilesError(500, "INTERNAL", "mkdir gagal")
        return JSONObject().put("path", rel).put("created_at", System.currentTimeMillis() / 1000)
    }

    fun rename(rawFrom: String, rawTo: String): JSONObject {
        val src = normalizeRel(rawFrom)
        val dst = normalizeRel(rawTo)
        if (src.isEmpty() || dst.isEmpty()) throw FilesError(400, "INVALID_PATH", "path kosong")
        val srcFile = resolveInRoot(src)
        val dstFile = resolveDeep(dst)
        if (!srcFile.exists()) throw FilesError(404, "NOT_FOUND", "sumber nggak ada")
        if (dstFile.exists()) throw FilesError(409, "CONFLICT", "target udah ada")
        dstFile.parentFile?.mkdirs()
        if (!srcFile.renameTo(dstFile)) throw FilesError(500, "INTERNAL", "rename gagal")
        return JSONObject().put("from", src).put("to", dst)
    }

    // validasi nama upload (docs ideas §5.1: nolak /, \, .., kontrol)
    fun validateName(name: String) {
        if (name.isEmpty() || name == "." || name == ".." ||
            name.contains('/') || name.contains('\\') ||
            name.any { it.code < 32 } ||
            name.toByteArray(Charsets.UTF_8).size > 255
        ) throw FilesError(400, "INVALID_PATH", "nama file nggak valid")
    }

    fun finalizeUpload(rawDir: String, name: String, tmp: File, overwrite: Boolean): JSONObject {
        validateName(name)
        val dir = normalizeRel(rawDir)
        val rel = if (dir.isEmpty()) name else "$dir/$name"
        val real = resolveDeep(rel)
        if (real.exists() && !overwrite) throw FilesError(409, "CONFLICT", "target udah ada")
        real.parentFile?.mkdirs()
        if (!tmp.renameTo(real)) {
            tmp.copyTo(real, overwrite = true)
            tmp.delete()
        }
        return JSONObject()
            .put("path", rel)
            .put("name", name)
            .put("size", real.length())
            .put("modified_at", real.lastModified() / 1000)
    }
}
