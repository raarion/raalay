// files.rs — operasi file + path safety + range + kind (kontrak §3)
use serde_json::json;
use std::fs;
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug)]
pub struct FilesError {
    pub status: u16,
    pub code: &'static str,
    pub message: String,
}

impl FilesError {
    pub fn new(status: u16, code: &'static str, message: &str) -> Self {
        Self {
            status,
            code,
            message: message.to_string(),
        }
    }
}

type FilesResult<T> = Result<T, FilesError>;

// ---------------------------------------------------------------- path ----
/// Normalisasi path relatif kontrak §3.1. "" = root.
pub fn normalize_rel(raw: &str) -> FilesResult<String> {
    if raw.contains('\\') {
        return Err(FilesError::new(400, "INVALID_PATH", "backslash nggak boleh"));
    }
    if raw.chars().any(|c| (c as u32) < 32) {
        return Err(FilesError::new(400, "INVALID_PATH", "karakter kontrol"));
    }
    if raw.starts_with('/') {
        return Err(FilesError::new(400, "INVALID_PATH", "leading slash"));
    }
    for seg in raw.split('/') {
        if seg == ".." {
            return Err(FilesError::new(400, "INVALID_PATH", "segmen .."));
        }
        if seg.is_empty() || seg == "." {
            continue;
        }
        if seg.len() > 255 {
            return Err(FilesError::new(400, "INVALID_PATH", "segmen > 255 byte"));
        }
    }
    let segs: Vec<&str> = raw.split('/').filter(|s| !s.is_empty() && *s != ".").collect();
    Ok(segs.join("/"))
}

/// Hilangkan prefix \\?\ (Windows canonicalize) biar prefix check konsisten.
fn strip_unc(p: &Path) -> String {
    let s = p.to_string_lossy().to_string();
    s.strip_prefix(r"\\?\").unwrap_or(&s).to_string()
}

/// Resolve + realpath prefix check (kontrak §5.1). Untuk path yang belum ada
/// (upload/mkdir), parent di-canonicalize lalu nama final divalidasi.
pub fn resolve_in_root(root: &Path, rel: &str) -> FilesResult<PathBuf> {
    let root_real = fs::canonicalize(root).map_err(|_| {
        FilesError::new(500, "INTERNAL", "transfer root nggak bisa dibaca")
    })?;
    if rel.is_empty() {
        return Ok(root_real);
    }
    let candidate = root_real.join(rel);
    // coba canonicalize; kalau belum ada, canonicalize parent
    match fs::canonicalize(&candidate) {
        Ok(real) => Ok(check_prefix(root_real, real)?),
        Err(_) => {
            let parent = candidate
                .parent()
                .ok_or_else(|| FilesError::new(400, "INVALID_PATH", "path ngaco"))?;
            let parent_real = fs::canonicalize(parent).map_err(|_| {
                FilesError::new(404, "NOT_FOUND", "direktori induk nggak ada")
            })?;
            check_prefix(root_real, parent_real.clone())?;
            let name = candidate
                .file_name()
                .ok_or_else(|| FilesError::new(400, "INVALID_PATH", "nama ngaco"))?;
            Ok(parent_real.join(name))
        }
    }
}

/// Resolve utk path dalam yang BELUM ADA (mkdir nested / rename target):
/// canonicalize ancestor terdalam yang ada, cek prefix, terus gabung sisa segmen.
/// Segmen udah divalidasi normalize_rel (tanpa ".."), tapi symlink di tengah
/// tetap dicek tiap level biar nggak bisa kabur keluar root.
pub fn resolve_deep(root: &Path, rel: &str) -> FilesResult<PathBuf> {
    let root_real = fs::canonicalize(root).map_err(|_| {
        FilesError::new(500, "INTERNAL", "transfer root nggak bisa dibaca")
    })?;
    if rel.is_empty() {
        return Ok(root_real);
    }
    let mut cur = root_real.clone();
    for seg in rel.split('/') {
        if seg.is_empty() {
            continue;
        }
        let next = cur.join(seg);
        match fs::canonicalize(&next) {
            Ok(real) => {
                check_prefix(root_real.clone(), real.clone())?;
                cur = real;
            }
            Err(_) => {
                check_prefix(root_real.clone(), cur.clone())?;
                cur = next; // belum ada: jalur baru di bawah ancestor tervalidasi
            }
        }
    }
    Ok(cur)
}

fn check_prefix(root_real: PathBuf, real: PathBuf) -> FilesResult<PathBuf> {
    let root_s = strip_unc(&root_real) + std::path::MAIN_SEPARATOR_STR;
    let real_s = strip_unc(&real);
    if real_s == strip_unc(&root_real) || real_s.starts_with(&root_s) {
        Ok(real)
    } else {
        Err(FilesError::new(400, "INVALID_PATH", "keluar transfer root"))
    }
}

// ---------------------------------------------------------------- kind ----
pub fn file_kind(name: &str) -> &'static str {
    let ext = name.rsplit('.').next().unwrap_or("").to_lowercase();
    let has_ext = name.contains('.');
    if !has_ext {
        return "other";
    }
    match ext.as_str() {
        "txt" | "md" | "json" | "csv" | "log" | "xml" | "yml" | "yaml" | "js"
        | "css" | "py" | "html" | "ini" | "conf" | "sh" | "toml" | "rs" | "kt" => "text",
        "png" | "jpg" | "jpeg" | "gif" | "webp" | "bmp" | "svg" | "ico" => "image",
        "mp4" | "webm" | "mkv" | "mov" | "avi" => "video",
        "mp3" | "wav" | "ogg" | "flac" | "m4a" => "audio",
        "pdf" => "pdf",
        "zip" | "tar" | "gz" | "tgz" | "bz2" | "xz" | "rar" | "7z" => "archive",
        _ => "other",
    }
}

pub fn mime_for(name: &str) -> String {
    let lower = name.to_lowercase();
    if lower.ends_with(".html") || lower.ends_with(".htm") {
        return "text/plain; charset=utf-8".into(); // nggak dieksekusi di konteks host
    }
    if lower.ends_with(".svg") {
        return "image/svg+xml".into();
    }
    if lower.ends_with(".json") {
        return "application/json".into();
    }
    if lower.ends_with(".webm") {
        return "video/webm".into();
    }
    if lower.ends_with(".mp4") {
        return "video/mp4".into();
    }
    if lower.ends_with(".webp") {
        return "image/webp".into();
    }
    if lower.ends_with(".pdf") {
        return "application/pdf".into();
    }
    if lower.ends_with(".png") {
        return "image/png".into();
    }
    if lower.ends_with(".jpg") || lower.ends_with(".jpeg") {
        return "image/jpeg".into();
    }
    if lower.ends_with(".gif") {
        return "image/gif".into();
    }
    if lower.ends_with(".mp3") {
        return "audio/mpeg".into();
    }
    if lower.ends_with(".wav") {
        return "audio/wav".into();
    }
    if file_kind(name) == "text" {
        return "text/plain; charset=utf-8".into();
    }
    "application/octet-stream".into()
}

// ------------------------------------------------------------- listing ----
fn entry_payload(root: &Path, rel: &str, real: &Path) -> serde_json::Value {
    let name = rel.rsplit('/').next().unwrap_or(rel);
    let meta = fs::metadata(real).ok();
    let is_dir = meta.as_ref().map(|m| m.is_dir()).unwrap_or(false);
    let mtime = meta
        .as_ref()
        .and_then(|m| m.modified().ok())
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let mut payload = json!({
        "name": name,
        "path": rel,
        "type": if is_dir { "directory" } else { "file" },
        "size": if is_dir { serde_json::Value::Null } else { json!(meta.map(|m| m.len()).unwrap_or(0)) },
        "modified_at": mtime,
        "readable": true,
        "writable": true,
    });
    if !is_dir {
        payload["kind"] = json!(file_kind(name));
    }
    let _ = root;
    payload
}

pub fn list_dir(root: &Path, raw_rel: &str, include_hidden: bool) -> FilesResult<serde_json::Value> {
    let rel = normalize_rel(raw_rel)?;
    let real = resolve_in_root(root, &rel)?;
    if !real.is_dir() {
        return Err(FilesError::new(404, "NOT_FOUND", "direktori nggak ada"));
    }
    let mut entries = Vec::new();
    let read_dir = fs::read_dir(&real)
        .map_err(|_| FilesError::new(404, "NOT_FOUND", "direktori nggak bisa dibaca"))?;
    for item in read_dir.flatten() {
        let name = item.file_name().to_string_lossy().to_string();
        if name.starts_with('.') && !include_hidden {
            continue; // dotfile hidden default (kontrak §3.1)
        }
        let child_rel = if rel.is_empty() {
            name.clone()
        } else {
            format!("{}/{}", rel, name)
        };
        // symlink keluar root -> skip (kontrak §5.5)
        match resolve_in_root(root, &child_rel) {
            Ok(child_real) => entries.push(entry_payload(root, &child_rel, &child_real)),
            Err(_) => continue,
        }
    }
    Ok(json!({"path": rel, "entries": entries}))
}

pub fn stat_entry(root: &Path, raw_rel: &str) -> FilesResult<serde_json::Value> {
    let rel = normalize_rel(raw_rel)?;
    let real = resolve_in_root(root, &rel)?;
    if !real.exists() {
        return Err(FilesError::new(404, "NOT_FOUND", "nggak ada"));
    }
    Ok(entry_payload(root, &rel, &real))
}

// ------------------------------------------------------------ download ----
#[derive(Debug)]
pub struct RangeSpec {
    pub start: u64,
    pub end: u64,
}

/// Parse Range kontrak §3.3: bytes=START-END | bytes=START- | bytes=-N
pub fn parse_range(header: &str, total: u64) -> Result<Option<RangeSpec>, FilesError> {
    let s = header.trim();
    let rest = match s.strip_prefix("bytes=") {
        Some(r) => r,
        None => return Ok(None), // bukan format bytes -> abaikan, kirim penuh
    };
    let first = rest.split(',').next().unwrap_or("").trim();
    let (a, b) = match first.split_once('-') {
        Some(x) => x,
        None => return Ok(None),
    };
    let spec = if a.is_empty() {
        let n: u64 = b.parse().map_err(|_| {
            FilesError::new(416, "INTERNAL", "range ngaco")
        })?;
        if n == 0 || total == 0 {
            return Err(FilesError::new(416, "INTERNAL", "range nggak bisa dipenuhi"));
        }
        let start = total.saturating_sub(n);
        RangeSpec {
            start,
            end: total - 1,
        }
    } else {
        let start: u64 = a.parse().map_err(|_| {
            FilesError::new(416, "INTERNAL", "range ngaco")
        })?;
        let end = if b.is_empty() {
            total.saturating_sub(1)
        } else {
            b.parse::<u64>()
                .unwrap_or(total.saturating_sub(1))
                .min(total.saturating_sub(1))
        };
        if start > end || start >= total {
            return Err(FilesError::new(416, "INTERNAL", "range nggak bisa dipenuhi"));
        }
        RangeSpec { start, end }
    };
    Ok(Some(spec))
}

/// Buka file buat download. Return (path, name, mime, total, range).
pub fn open_download(
    root: &Path,
    raw_rel: &str,
    range_header: Option<&str>,
) -> FilesResult<(PathBuf, String, String, u64, Option<RangeSpec>)> {
    let rel = normalize_rel(raw_rel)?;
    let real = resolve_in_root(root, &rel)?;
    if !real.is_file() {
        // direktori juga NOT_FOUND (kontrak §3.3)
        return Err(FilesError::new(404, "NOT_FOUND", "file nggak ada"));
    }
    let total = fs::metadata(&real).map(|m| m.len()).unwrap_or(0);
    let name = rel.rsplit('/').next().unwrap_or(&rel).to_string();
    let mime = mime_for(&name);
    let range = match range_header {
        Some(h) if !h.is_empty() => parse_range(h, total)?,
        _ => None,
    };
    Ok((real, name, mime, total, range))
}

// ---------------------------------------------------------------- text ----
pub fn read_text(root: &Path, raw_rel: &str) -> FilesResult<serde_json::Value> {
    let rel = normalize_rel(raw_rel)?;
    let real = resolve_in_root(root, &rel)?;
    if !real.is_file() {
        return Err(FilesError::new(404, "NOT_FOUND", "file nggak ada"));
    }
    let meta = fs::metadata(&real).map_err(|_| FilesError::new(500, "INTERNAL", "stat gagal"))?;
    let size = meta.len();
    if size > crate::config::c_u64("max_text_edit_bytes") {
        return Err(FilesError::new(413, "TOO_LARGE", "file > 2 MiB"));
    }
    let data = fs::read(&real).map_err(|_| FilesError::new(500, "INTERNAL", "baca gagal"))?;
    let text = String::from_utf8(data).map_err(|_| {
        FilesError::new(400, "INVALID_BODY", "file bukan teks UTF-8 yang valid")
    })?;
    let mtime = meta
        .modified()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    Ok(json!({
        "path": rel,
        "content": text,
        "encoding": "utf-8",
        "size": size,
        "modified_at": mtime,
    }))
}

pub fn write_text(
    root: &Path,
    raw_rel: &str,
    content: &str,
    if_modified_since: Option<i64>,
) -> FilesResult<serde_json::Value> {
    let rel = normalize_rel(raw_rel)?;
    let real = resolve_in_root(root, &rel)?;
    if !real.is_file() {
        return Err(FilesError::new(404, "NOT_FOUND", "file harus udah ada"));
    }
    let data = content.as_bytes();
    if data.len() as u64 > crate::config::c_u64("max_text_edit_bytes") {
        return Err(FilesError::new(413, "TOO_LARGE", "konten > 2 MiB"));
    }
    let meta = fs::metadata(&real).map_err(|_| FilesError::new(500, "INTERNAL", "stat gagal"))?;
    let mtime = meta
        .modified()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    if let Some(ims) = if_modified_since {
        if ims != mtime {
            return Err(FilesError::new(409, "CONFLICT", "file berubah sejak dibaca"));
        }
    }
    let mut f = fs::File::create(&real).map_err(|_| FilesError::new(500, "INTERNAL", "tulis gagal"))?;
    f.write_all(data)
        .map_err(|_| FilesError::new(500, "INTERNAL", "tulis gagal"))?;
    let new_mtime = fs::metadata(&real)
        .ok()
        .and_then(|m| m.modified().ok())
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    Ok(json!({
        "path": rel,
        "size": data.len(),
        "modified_at": new_mtime,
    }))
}

// --------------------------------------------------------------- mutasi ----
pub fn delete(root: &Path, raw_rel: &str, recursive: bool) -> FilesResult<()> {
    let rel = normalize_rel(raw_rel)?;
    if rel.is_empty() {
        return Err(FilesError::new(400, "INVALID_PATH", "nggak boleh hapus root"));
    }
    let real = resolve_in_root(root, &rel)?;
    if !real.exists() {
        return Err(FilesError::new(404, "NOT_FOUND", "nggak ada"));
    }
    if real.is_dir() {
        if !recursive {
            let empty = fs::read_dir(&real)
                .map(|mut d| d.next().is_none())
                .unwrap_or(true);
            if !empty {
                return Err(FilesError::new(409, "CONFLICT", "direktori nggak kosong"));
            }
            return Err(FilesError::new(400, "INVALID_BODY", "hapus dir wajib recursive=true"));
        }
        fs::remove_dir_all(&real)
            .map_err(|_| FilesError::new(500, "INTERNAL", "hapus gagal"))?;
    } else {
        fs::remove_file(&real).map_err(|_| FilesError::new(500, "INTERNAL", "hapus gagal"))?;
    }
    Ok(())
}

pub fn mkdir(root: &Path, raw_rel: &str) -> FilesResult<serde_json::Value> {
    let rel = normalize_rel(raw_rel)?;
    if rel.is_empty() {
        return Err(FilesError::new(400, "INVALID_PATH", "path kosong"));
    }
    let real = resolve_deep(root, &rel)?;
    if real.exists() {
        return Err(FilesError::new(409, "CONFLICT", "udah ada"));
    }
    fs::create_dir_all(&real).map_err(|_| FilesError::new(500, "INTERNAL", "mkdir gagal"))?;
    let created = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    Ok(json!({"path": rel, "created_at": created}))
}

pub fn rename(root: &Path, raw_from: &str, raw_to: &str) -> FilesResult<serde_json::Value> {
    let src = normalize_rel(raw_from)?;
    let dst = normalize_rel(raw_to)?;
    if src.is_empty() || dst.is_empty() {
        return Err(FilesError::new(400, "INVALID_PATH", "path kosong"));
    }
    let src_real = resolve_in_root(root, &src)?;
    let dst_real = resolve_deep(root, &dst)?;
    if !src_real.exists() {
        return Err(FilesError::new(404, "NOT_FOUND", "sumber nggak ada"));
    }
    if dst_real.exists() {
        return Err(FilesError::new(409, "CONFLICT", "target udah ada"));
    }
    // parent target dibikin kalau belum ada (os.renames di Python)
    if let Some(parent) = dst_real.parent() {
        fs::create_dir_all(parent)
            .map_err(|_| FilesError::new(500, "INTERNAL", "bikin induk gagal"))?;
    }
    fs::rename(&src_real, &dst_real)
        .map_err(|_| FilesError::new(500, "INTERNAL", "rename gagal"))?;
    Ok(json!({"from": src, "to": dst}))
}

/// Copy file dari tmp upload ke target + payload 201 (kontrak §3.4).
pub fn finalize_upload(
    root: &Path,
    raw_dir: &str,
    name: &str,
    tmp: &Path,
    overwrite: bool,
) -> FilesResult<serde_json::Value> {
    // validasi nama: nolak /, \, .., kontrol (docs ideas §5.1)
    if name.is_empty()
        || name.contains('/')
        || name.contains('\\')
        || name == "."
        || name == ".."
        || name.chars().any(|c| (c as u32) < 32)
        || name.len() > 255
    {
        return Err(FilesError::new(400, "INVALID_PATH", "nama file nggak valid"));
    }
    let rel_dir = normalize_rel(raw_dir)?;
    let rel = if rel_dir.is_empty() {
        name.to_string()
    } else {
        format!("{}/{}", rel_dir, name)
    };
    let real = resolve_deep(root, &rel)?;
    if real.exists() && !overwrite {
        return Err(FilesError::new(409, "CONFLICT", "target udah ada"));
    }
    if let Some(parent) = real.parent() {
        fs::create_dir_all(parent)
            .map_err(|_| FilesError::new(404, "NOT_FOUND", "direktori target nggak ada"))?;
    }
    fs::rename(tmp, &real).or_else(|_| {
        // lintas drive: copy + hapus
        fs::copy(tmp, &real).map_err(|_| FilesError::new(500, "INTERNAL", "simpan gagal"))?;
        let _ = fs::remove_file(tmp);
        Ok::<(), FilesError>(())
    })?;
    let meta = fs::metadata(&real).map_err(|_| FilesError::new(500, "INTERNAL", "stat gagal"))?;
    let mtime = meta
        .modified()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    Ok(json!({
        "path": rel,
        "name": name,
        "size": meta.len(),
        "modified_at": mtime,
    }))
}

// ---- test unit logic non-GUI ----
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalize_rejects_traversal() {
        assert!(normalize_rel("../etc/passwd").is_err());
        assert!(normalize_rel("a/../b").is_err());
        assert!(normalize_rel("/etc").is_err());
        assert!(normalize_rel("..\\win").is_err());
        assert_eq!(normalize_rel("a/b.txt").unwrap(), "a/b.txt");
        assert_eq!(normalize_rel("").unwrap(), "");
        assert_eq!(normalize_rel("./a/./b").unwrap(), "a/b");
    }

    #[test]
    fn parse_range_cases() {
        let r = parse_range("bytes=0-99", 1000).unwrap().unwrap();
        assert_eq!((r.start, r.end), (0, 99));
        let r = parse_range("bytes=500-", 1000).unwrap().unwrap();
        assert_eq!((r.start, r.end), (500, 999));
        let r = parse_range("bytes=-100", 1000).unwrap().unwrap();
        assert_eq!((r.start, r.end), (900, 999));
        assert!(parse_range("bytes=9999-", 1000).is_err()); // 416
        assert!(parse_range("other/1", 1000).unwrap().is_none()); // bukan bytes
    }

    #[test]
    fn resolve_blocks_escape_via_dotdot() {
        let dir = std::env::temp_dir().join("raalay-test-traversal");
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        // defense-in-depth: walau normalize_rel udah nolak "..", resolve_in_root
        // yang dipanggil dgn rel mentah tetap WAJIB nolak path keluar root
        assert!(resolve_in_root(&dir, "..").is_err());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn kind_detection() {
        assert_eq!(file_kind("a.txt"), "text");
        assert_eq!(file_kind("a.PNG"), "image");
        assert_eq!(file_kind("a.mp4"), "video");
        assert_eq!(file_kind("a.pdf"), "pdf");
        assert_eq!(file_kind("a.zip"), "archive");
        assert_eq!(file_kind("a.ngaco"), "other");
    }
}