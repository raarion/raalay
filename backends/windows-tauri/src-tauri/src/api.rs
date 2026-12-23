// api.rs — handler endpoint /api/* (kontrak §2, §3) pakai axum
use axum::body::Body;
use axum::extract::multipart::Multipart;
use axum::extract::FromRequest;
use axum::extract::{Query, State};
use axum::http::header::{AUTHORIZATION, CONTENT_RANGE, CONTENT_TYPE, RANGE};
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Response};
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU16, Ordering};
use std::sync::mpsc;
use std::sync::Arc;
use std::time::Instant;

use crate::auth::AuthError;
use crate::files::{self, FilesError};
use crate::ws::WsHub;

pub struct AppState {
    pub root: PathBuf,
    pub frontend_dir: PathBuf,
    pub auth: crate::auth::AuthManager,
    pub started_at: Instant,
    pub hub: WsHub,
    pub port_tx: mpsc::Sender<u16>,
    pub host_ip: String,
}

pub type SharedState = Arc<AppState>;

static BOUND_PORT: AtomicU16 = AtomicU16::new(0);

pub fn set_bound_port(port: u16) {
    BOUND_PORT.store(port, Ordering::SeqCst);
}

pub fn get_bound_port() -> u16 {
    BOUND_PORT.load(Ordering::SeqCst)
}

// ---- error envelope standar (kontrak §1.4) ----
pub struct ApiError {
    pub status: StatusCode,
    pub code: &'static str,
    pub message: String,
}

impl ApiError {
    pub fn new(status: StatusCode, code: &'static str, message: &str) -> Self {
        Self {
            status,
            code,
            message: message.to_string(),
        }
    }
}

impl From<FilesError> for ApiError {
    fn from(e: FilesError) -> Self {
        ApiError::new(
            StatusCode::from_u16(e.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR),
            e.code,
            &e.message,
        )
    }
}

impl From<AuthError> for ApiError {
    fn from(e: AuthError) -> Self {
        ApiError::new(
            StatusCode::from_u16(e.status).unwrap_or(StatusCode::UNAUTHORIZED),
            e.code,
            &e.message,
        )
    }
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        let body = json!({"error": {"code": self.code, "message": self.message}});
        (self.status, axum::Json(body)).into_response()
    }
}

type ApiResult = Result<Response, ApiError>;

// ---- JSON body parsing manual: rejection default axum nggak pakai envelope
// kontrak §1.4, jadi semua body JSON diparse manual dari Bytes ----
fn parse_json_body(bytes: &axum::body::Bytes) -> Result<Value, ApiError> {
    if bytes.is_empty() {
        return Err(ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "Body JSON kosong"));
    }
    if bytes.len() > (1 << 22) {
        return Err(ApiError::new(StatusCode::PAYLOAD_TOO_LARGE, "TOO_LARGE", "Body kegedean"));
    }
    serde_json::from_slice(bytes)
        .map_err(|_| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "JSON rusak"))
}

async fn read_body(req: axum::extract::Request) -> Result<axum::body::Bytes, ApiError> {
    use axum::body::to_bytes;
    to_bytes(req.into_body(), (1 << 22))
        .await
        .map_err(|_| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "Body nggak kebaca"))
}

// buat handler yang butuh body JSON: ambil dari Request, parse manual


// ---- helper ----
fn ok_json(value: Value) -> ApiResult {
    Ok((StatusCode::OK, axum::Json(value)).into_response())
}

fn ok_created(value: Value) -> ApiResult {
    Ok((StatusCode::CREATED, axum::Json(value)).into_response())
}

fn no_content() -> ApiResult {
    Ok(StatusCode::NO_CONTENT.into_response())
}

fn auth_header_token(headers: &HeaderMap) -> Option<String> {
    headers
        .get(AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.strip_prefix("Bearer "))
        .map(|t| t.trim().to_string())
}

fn require_session(
    state: &AppState,
    headers: &HeaderMap,
    query_token: Option<&String>,
) -> Result<crate::auth::Session, ApiError> {
    let token = auth_header_token(headers)
        .or_else(|| query_token.cloned())
        .ok_or_else(|| {
            ApiError::new(StatusCode::UNAUTHORIZED, "AUTH_REQUIRED", "Token hilang atau kadaluarsa")
        })?;
    state.auth.validate(&token).ok_or_else(|| {
        ApiError::new(StatusCode::UNAUTHORIZED, "AUTH_REQUIRED", "Token hilang atau kadaluarsa")
    })
}

fn hostname() -> String {
    std::env::var("COMPUTERNAME")
        .or_else(|_| std::env::var("HOSTNAME"))
        .unwrap_or_else(|_| "HOST".to_string())
}

// ---- health & info (kontrak §2.1, §2.2) ----
pub async fn health(State(state): State<SharedState>) -> ApiResult {
    ok_json(json!({
        "ok": true,
        "uptime_seconds": state.started_at.elapsed().as_secs(),
    }))
}

pub async fn info(State(state): State<SharedState>) -> ApiResult {
    let caps = json!({
        "upload": true,
        "download": true,
        "edit_text": true,
        "preview_text": true,
        "preview_image": true,
        "preview_video": true,
        "preview_audio": true,
        "preview_pdf": true,
        "mkdir": true,
        "rename": true,
        "delete": true,
        "qr_pairing": true,
        "websocket": true,
        "max_upload_bytes": crate::config::c_u64("max_upload_bytes"),
    });
    ok_json(json!({
        "app": crate::config::app_name(),
        "version": crate::config::version(),
        "contract_version": crate::config::contract_version(),
        "platform": "windows",
        "host_name": hostname(),
        "host_ip": state.host_ip,
        "port": get_bound_port(),
        "requires_auth": true,
        "auth_methods": crate::config::auth_methods(),
        "capabilities": caps,
        "transfer_dir_display": format!("~/{}", crate::config::c_str("transfer_dir_name")),
    }))
}

// ---- auth (kontrak §2.3-§2.7) ----
pub async fn login(
    State(state): State<SharedState>,
    axum::extract::ConnectInfo(addr): axum::extract::ConnectInfo<std::net::SocketAddr>,
    req: axum::extract::Request,
) -> ApiResult {
    let body = parse_json_body(&read_body(req).await?)?;
    let ip = addr.ip().to_string();
    if !body.is_object() || body.get("password").is_none() {
        return Err(ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "Field wajib hilang"));
    }
    if state.auth.rate_limited(&ip) {
        return Err(ApiError::new(
            StatusCode::TOO_MANY_REQUESTS,
            "RATE_LIMITED",
            "Kebanyakan percobaan. Coba lagi semenit.",
        ));
    }
    let password = body.get("password").and_then(|p| p.as_str()).unwrap_or("");
    let username = body
        .get("username")
        .and_then(|u| u.as_str())
        .unwrap_or("")
        .trim()
        .to_string();
    // host = login dari loopback (kontrak §2.3); guest dari LAN
    let role = if ip.starts_with("127.") || ip == "::1" { "host" } else { "guest" };
    if password.is_empty() || password != state.auth.password {
        state.auth.record_fail(&ip);
        return Err(ApiError::new(
            StatusCode::UNAUTHORIZED,
            "AUTH_FAILED",
            "Username atau password salah",
        ));
    }
    let name = if username.is_empty() {
        if role == "host" { "host".to_string() } else { "guest".to_string() }
    } else {
        username
    };
    let (token, expires) = state.auth.issue(role, &name);
    ok_json(json!({"token": token, "expires_at": expires, "role": role}))
}

pub async fn qr_exchange(
    State(state): State<SharedState>,
    req: axum::extract::Request,
) -> ApiResult {
    let body = parse_json_body(&read_body(req).await?)?;
    let code = body
        .get("qr_code")
        .and_then(|c| c.as_str())
        .ok_or_else(|| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "qr_code wajib ada"))?;
    let (token, expires) = state.auth.qr_exchange(code)?;
    ok_json(json!({"token": token, "expires_at": expires, "role": "guest"}))
}

pub async fn qr_generate(State(state): State<SharedState>, headers: HeaderMap) -> ApiResult {
    let sess = require_session(&state, &headers, None)?;
    if sess.role != "host" {
        return Err(ApiError::new(StatusCode::FORBIDDEN, "FORBIDDEN", "Cuma host yang boleh"));
    }
    let payload = state.auth.qr_generate(&state.host_ip, get_bound_port());
    ok_json(payload)
}

pub async fn logout(State(state): State<SharedState>, headers: HeaderMap) -> ApiResult {
    if let Some(token) = auth_header_token(&headers) {
        state.auth.revoke(&token);
    }
    no_content()
}

pub async fn me(
    State(state): State<SharedState>,
    headers: HeaderMap,
    Query(q): Query<std::collections::HashMap<String, String>>,
) -> ApiResult {
    let sess = require_session(&state, &headers, q.get("token"))?;
    ok_json(json!({
        "role": sess.role,
        "username": sess.username,
        "expires_at": sess.expires_at,
    }))
}

// ---- files (kontrak §3) ----
#[derive(serde::Deserialize)]
pub struct ListQuery {
    pub path: Option<String>,
    pub include_hidden: Option<String>,
    pub token: Option<String>,
}

pub async fn files_list(
    State(state): State<SharedState>,
    headers: HeaderMap,
    Query(q): Query<ListQuery>,
) -> ApiResult {
    // kontrak §1.3: token boleh lewat header ATAU query
    require_session(&state, &headers, q.token.as_ref())?;
    let path = q.path.unwrap_or_default();
    let include_hidden = q
        .include_hidden
        .map(|v| v == "true" || v == "1")
        .unwrap_or(false);
    ok_json(files::list_dir(&state.root, &path, include_hidden)?)
}

#[derive(serde::Deserialize)]
pub struct DownloadQuery {
    pub path: String,
    pub token: Option<String>,
    pub inline: Option<String>,
}

pub async fn files_download(
    State(state): State<SharedState>,
    headers: HeaderMap,
    Query(q): Query<DownloadQuery>,
) -> ApiResult {
    require_session(&state, &headers, q.token.as_ref())?;
    let inline = q.inline.map(|v| v == "1" || v == "true").unwrap_or(false);
    let range_header = headers
        .get(RANGE)
        .and_then(|v| v.to_str().ok())
        .map(String::from);

    let (real, name, mime, total, range) = match files::open_download(
        &state.root,
        &q.path,
        range_header.as_deref(),
    ) {
        Ok(v) => v,
        Err(e) => {
            if e.status == 416 {
                // range nggak bisa dipenuhi -> 416 + Content-Range */total (kontrak §3.3)
                let total_now = files::stat_entry(&state.root, &q.path)
                    .ok()
                    .and_then(|s| s["size"].as_u64())
                    .unwrap_or(0);
                return Ok(Response::builder()
                    .status(StatusCode::RANGE_NOT_SATISFIABLE)
                    .header(CONTENT_RANGE, format!("bytes */{}", total_now))
                    .body(Body::empty())
                    .unwrap());
            }
            return Err(e.into());
        }
    };

    let mut builder = Response::builder()
        .status(if range.is_some() {
            StatusCode::PARTIAL_CONTENT
        } else {
            StatusCode::OK
        })
        .header(CONTENT_TYPE, mime)
        .header("Accept-Ranges", "bytes"); // wajib buat seek video/audio
    if let Some(r) = &range {
        builder = builder.header(CONTENT_RANGE, format!("bytes {}-{}/{}", r.start, r.end, total));
    }
    let disp = if inline { "inline" } else { "attachment" };
    let safe_name = name.replace('"', "'").replace('\r', "").replace('\n', "");
    builder = builder.header("Content-Disposition", format!("{}; filename=\"{}\"", disp, safe_name));

    let len = match &range {
        Some(r) => r.end - r.start + 1,
        None => total,
    };
    // streaming async: tokio File + seek + take(len) -> ReaderStream
    let len64 = len as u64;
    match tokio::fs::File::open(&real).await {
        Ok(mut f) => {
            use tokio::io::{AsyncReadExt, AsyncSeekExt};
            let start = range.as_ref().map(|r| r.start).unwrap_or(0);
            f.seek(std::io::SeekFrom::Start(start)).await.map_err(|e| {
                ApiError::new(StatusCode::INTERNAL_SERVER_ERROR, "INTERNAL", &e.to_string())
            })?;
            let stream = tokio_util::io::ReaderStream::new(f.take(len64));
            builder
                .header(axum::http::header::CONTENT_LENGTH, len.to_string())
                .body(Body::from_stream(stream))
                .map_err(|e| ApiError::new(StatusCode::INTERNAL_SERVER_ERROR, "INTERNAL", &e.to_string()))
        }
        Err(e) => Err(ApiError::new(StatusCode::INTERNAL_SERVER_ERROR, "INTERNAL", &e.to_string())),
    }
}

#[derive(serde::Deserialize)]
pub struct ContentQuery {
    pub path: String,
    pub token: Option<String>,
}

pub async fn files_get_content(
    State(state): State<SharedState>,
    headers: HeaderMap,
    Query(q): Query<ContentQuery>,
) -> ApiResult {
    require_session(&state, &headers, q.token.as_ref())?;
    ok_json(files::read_text(&state.root, &q.path)?)
}

#[derive(serde::Deserialize)]
pub struct PutContentBody {
    pub path: String,
    pub content: String,
    pub encoding: Option<String>,
    pub if_modified_since: Option<i64>,
}

pub async fn files_put_content(
    State(state): State<SharedState>,
    headers: HeaderMap,
    req: axum::extract::Request,
) -> ApiResult {
    require_session(&state, &headers, None)?;
    let body: PutContentBody = serde_json::from_value(parse_json_body(&read_body(req).await?)?)
        .map_err(|_| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "Field wajib hilang"))?;
    let payload = files::write_text(&state.root, &body.path, &body.content, body.if_modified_since)?;
    state.hub.broadcast(
        "file.changed",
        json!({"path": body.path, "action": "modified"}),
    );
    ok_json(payload)
}

#[derive(serde::Deserialize)]
pub struct DeleteQuery {
    pub path: String,
    pub token: Option<String>,
    pub recursive: Option<String>,
}

pub async fn files_delete(
    State(state): State<SharedState>,
    headers: HeaderMap,
    Query(q): Query<DeleteQuery>,
) -> ApiResult {
    require_session(&state, &headers, q.token.as_ref())?;
    let recursive = q
        .recursive
        .map(|v| v == "true" || v == "1")
        .unwrap_or(false);
    let path = q.path.clone();
    files::delete(&state.root, &path, recursive)?;
    state
        .hub
        .broadcast("file.changed", json!({"path": path, "action": "deleted"}));
    no_content()
}

pub async fn files_mkdir(
    State(state): State<SharedState>,
    headers: HeaderMap,
    req: axum::extract::Request,
) -> ApiResult {
    require_session(&state, &headers, None)?;
    let body = parse_json_body(&read_body(req).await?)?;
    let path = body
        .get("path")
        .and_then(|p| p.as_str())
        .ok_or_else(|| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "path wajib ada"))?
        .to_string();
    let payload = files::mkdir(&state.root, &path)?;
    state
        .hub
        .broadcast("file.changed", json!({"path": path, "action": "created"}));
    ok_created(payload)
}

#[derive(serde::Deserialize)]
pub struct RenameBody {
    pub from: String,
    pub to: String,
}

pub async fn files_rename(
    State(state): State<SharedState>,
    headers: HeaderMap,
    req: axum::extract::Request,
) -> ApiResult {
    require_session(&state, &headers, None)?;
    let body: RenameBody = serde_json::from_value(parse_json_body(&read_body(req).await?)?)
        .map_err(|_| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "Field wajib hilang"))?;
    let payload = files::rename(&state.root, &body.from, &body.to)?;
    state
        .hub
        .broadcast("file.changed", json!({"path": body.to, "action": "created"}));
    ok_json(payload)
}

#[derive(serde::Deserialize)]
pub struct StatQuery {
    pub path: String,
    pub token: Option<String>,
}

pub async fn files_stat(
    State(state): State<SharedState>,
    headers: HeaderMap,
    Query(q): Query<StatQuery>,
) -> ApiResult {
    require_session(&state, &headers, q.token.as_ref())?;
    ok_json(files::stat_entry(&state.root, &q.path)?)
}

// ---- multipart upload streaming (kontrak §3.4) ----
pub async fn files_upload(
    State(state): State<SharedState>,
    headers: HeaderMap,
    req: axum::extract::Request,
) -> ApiResult {
    require_session(&state, &headers, None)?;
    // content-type dicek manual biar rejection-nya pakai envelope kontrak
    let ctype = req
        .headers()
        .get(CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("")
        .to_string();
    if !ctype.starts_with("multipart/form-data") {
        return Err(ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "Wajib multipart/form-data"));
    }
    let mut multipart = Multipart::from_request(req, &())
        .await
        .map_err(|rej| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", &format!("multipart rusak: {}", rej.body_text())))?;
    let max = crate::config::c_u64("max_upload_bytes");

    let mut file_tmp: Option<PathBuf> = None;
    let mut file_name: Option<String> = None;
    let mut target_dir = String::new();
    let mut name_override: Option<String> = None;
    let mut overwrite = false;

    while let Some(mut field) = multipart
        .next_field()
        .await
        .map_err(|e| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", &format!("multipart rusak: {}", e)))?
    {
        let field_name = field.name().unwrap_or("").to_string();
        if field.file_name().is_some() {
            // part file: stream ke tmp file, enforce max_upload_bytes
            let original_name = field.file_name().unwrap_or("file").to_string();
            let tmp = state.root.join(format!(
                ".raalay-upload-{}-{}.tmp",
                std::process::id(),
                uuid::Uuid::new_v4().simple()
            ));
            let mut written: u64 = 0;
            let mut out = std::fs::File::create(&tmp).map_err(|_| {
                ApiError::new(StatusCode::INTERNAL_SERVER_ERROR, "INTERNAL", "tmp gagal")
            })?;
            loop {
                match field.chunk().await {
                    Ok(Some(bytes)) => {
                        written += bytes.len() as u64;
                        if written > max {
                            let _ = std::fs::remove_file(&tmp);
                            return Err(ApiError::new(
                                StatusCode::PAYLOAD_TOO_LARGE,
                                "TOO_LARGE",
                                "Kelebihan max_upload_bytes",
                            ));
                        }
                        use std::io::Write;
                        out.write_all(&bytes).map_err(|_| {
                            ApiError::new(StatusCode::INTERNAL_SERVER_ERROR, "INTERNAL", "tulis tmp gagal")
                        })?;
                    }
                    Ok(None) => break,
                    Err(e) => {
                        // body kepotong -> partial dibuang (kontrak §6.3)
                        let _ = std::fs::remove_file(&tmp);
                        return Err(ApiError::new(
                            StatusCode::BAD_REQUEST,
                            "INVALID_BODY",
                            &format!("body kepotong: {}", e),
                        ));
                    }
                }
            }
            file_tmp = Some(tmp);
            file_name = Some(original_name);
        } else {
            let value = field
                .text()
                .await
                .map_err(|_| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "field rusak"))?;
            match field_name.as_str() {
                "path" => target_dir = value,
                "name" => name_override = Some(value),
                "overwrite" => overwrite = value == "true" || value == "1",
                _ => {}
            }
        }
    }

    let tmp = file_tmp
        .ok_or_else(|| ApiError::new(StatusCode::BAD_REQUEST, "INVALID_BODY", "Part file wajib ada"))?;
    let original = file_name.unwrap_or_else(|| "file".to_string());
    let name = name_override.unwrap_or(original);

    let payload = files::finalize_upload(&state.root, &target_dir, &name, &tmp, overwrite)?;
    state.hub.broadcast(
        "file.changed",
        json!({"path": payload["path"], "action": "created", "size": payload["size"]}),
    );
    ok_created(payload)
}
