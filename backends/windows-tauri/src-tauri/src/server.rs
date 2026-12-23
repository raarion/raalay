// server.rs — router axum: /api/* + /ws + frontend statis + CORS (204 preflight)
use axum::body::Body;
use axum::http::{header, HeaderValue, Request, StatusCode};
use axum::middleware::{self, Next};
use axum::extract::{Query, State};
use axum::routing::{get, post};
use axum::Router;
use std::net::SocketAddr;
use std::sync::Arc;
use crate::api::{self, AppState, SharedState};
use crate::config;

// CORS manual sesuai kontrak §5.7 (tower-http CorsLayer balikin 200 buat
// preflight; kontrak minta 204):
//   Access-Control-Allow-Origin: *
//   Access-Control-Allow-Methods: GET, POST, PUT, DELETE, OPTIONS
//   Access-Control-Allow-Headers: Authorization, Content-Type
//   Access-Control-Max-Age: 600
async fn cors_middleware(req: Request<Body>, next: Next) -> axum::response::Response {
    let is_preflight = req.method() == axum::http::Method::OPTIONS;
    let mut resp = if is_preflight {
        // preflight dijawab langsung 204, nggak usah ke router
        StatusCode::NO_CONTENT.into_response()
    } else {
        next.run(req).await
    };
    let headers = resp.headers_mut();
    headers.insert(header::ACCESS_CONTROL_ALLOW_ORIGIN, HeaderValue::from_static("*"));
    headers.insert(
        header::ACCESS_CONTROL_ALLOW_METHODS,
        HeaderValue::from_static("GET, POST, PUT, DELETE, OPTIONS"),
    );
    headers.insert(
        header::ACCESS_CONTROL_ALLOW_HEADERS,
        HeaderValue::from_static("Authorization, Content-Type"),
    );
    headers.insert(header::ACCESS_CONTROL_MAX_AGE, HeaderValue::from_static("600"));
    resp
}

pub fn build_router(state: SharedState) -> Router {
    Router::new()
        // --- health & info (tanpa auth, kontrak §1.3) ---
        .route("/api/health", get(api::health))
        .route("/api/info", get(api::info))
        // --- auth ---
        .route("/api/auth/login", post(api::login))
        .route("/api/auth/qr", post(api::qr_exchange))
        .route("/api/auth/qr/generate", get(api::qr_generate))
        .route("/api/auth/logout", post(api::logout))
        .route("/api/auth/me", get(api::me))
        // --- files ---
        .route("/api/files", get(api::files_list).delete(api::files_delete))
        .route("/api/files/download", get(api::files_download))
        .route("/api/files/content", get(api::files_get_content).put(api::files_put_content))
        .route("/api/files/upload", post(api::files_upload))
        .route("/api/files/mkdir", post(api::files_mkdir))
        .route("/api/files/rename", post(api::files_rename))
        .route("/api/files/stat", get(api::files_stat))
        // --- websocket (kontrak §4) ---
        .route("/ws", get(ws_handler))
        // --- frontend statis + fallback ---
        .fallback(serve_static)
        .layer(axum::extract::DefaultBodyLimit::max(
            // axum default 2 MB bikin upload besar keblokir di extractor;
            // batas asli ditegakkan manual di files_upload (kontrak §3.4)
            (config::c_u64("max_upload_bytes") + (1 << 20)) as usize,
        ))
        .with_state(state.clone())
        .layer(middleware::from_fn(cors_middleware))
}

use axum::response::{IntoResponse, Response};

async fn ws_handler(
    ws: axum::extract::ws::WebSocketUpgrade,
    Query(q): Query<std::collections::HashMap<String, String>>,
    State(state): State<SharedState>,
) -> Response {
    let token = q.get("token").cloned().unwrap_or_default();
    let valid = state.auth.validate(&token).is_some();
    if !valid {
        // kontrak §4.3: token invalid -> tolak (401 sebelum upgrade)
        return (
            StatusCode::UNAUTHORIZED,
            axum::Json(serde_json::json!({"error": {"code": "AUTH_REQUIRED", "message": "Token hilang atau kadaluarsa"}})),
        )
            .into_response();
    }
    let clients = state.hub.shared();
    ws.on_upgrade(move |socket| crate::ws::run_connection(socket, clients))
}

// ---- frontend statis (dengan path safety, kontrak §5.1) ----
async fn serve_static(State(state): State<SharedState>, req: Request<Body>) -> Response {
    let raw_path = req.uri().path();
    // /api/* & /ws nggak dikenal -> 404 envelope, BUKAN index.html
    if raw_path.starts_with("/api/") || raw_path == "/ws" {
        return (
            StatusCode::NOT_FOUND,
            axum::Json(serde_json::json!({"error": {"code": "NOT_FOUND", "message": "Endpoint nggak ada"}})),
        )
            .into_response();
    }
    let path = raw_path.trim_start_matches('/');
    let rel = if path.is_empty() || path.ends_with('/') {
        format!("{}index.html", path)
    } else {
        path.to_string()
    };
    // normpath + prefix check
    let root = state.frontend_dir.clone();
    let full = dedot(root.join(&rel));
    let root_canon = std::fs::canonicalize(&root).unwrap_or(root.clone());
    let allowed = std::fs::canonicalize(&full)
        .map(|c| c.starts_with(&root_canon))
        .unwrap_or(false);

    let final_path = if allowed && full.is_file() {
        full
    } else {
        // SPA-ish: ?qr= & ?host_token= tetap ke index.html
        root.join("index.html")
    };
    match tokio::fs::read(&final_path).await {
        Ok(bytes) => {
            let mime = mime_for_path(&final_path);
            (
                StatusCode::OK,
                [(header::CONTENT_TYPE, mime)],
                bytes,
            )
                .into_response()
        }
        Err(_) => (
            StatusCode::NOT_FOUND,
            axum::Json(serde_json::json!({"error": {"code": "NOT_FOUND", "message": "Frontend nggak ada"}})),
        )
            .into_response(),
    }
}

/// Normpath manual (buang ".." dan "." dari path gabungan).
fn dedot(p: std::path::PathBuf) -> std::path::PathBuf {
    use std::path::Component;
    let mut out = std::path::PathBuf::new();
    for comp in p.components() {
        match comp {
            Component::CurDir => {}
            Component::ParentDir => {
                out.pop();
            }
            other => out.push(other.as_os_str()),
        }
    }
    out
}

fn mime_for_path(p: &std::path::Path) -> String {
    let lower = p.to_string_lossy().to_lowercase();
    if lower.ends_with(".html") || lower.ends_with(".htm") {
        return "text/html; charset=utf-8".into();
    }
    if lower.ends_with(".css") {
        return "text/css; charset=utf-8".into();
    }
    if lower.ends_with(".js") {
        return "application/javascript".into();
    }
    if lower.ends_with(".json") || lower.ends_with(".webmanifest") {
        return "application/json".into();
    }
    if lower.ends_with(".svg") {
        return "image/svg+xml".into();
    }
    if lower.ends_with(".png") {
        return "image/png".into();
    }
    if lower.ends_with(".ico") {
        return "image/x-icon".into();
    }
    "application/octet-stream".into()
}

/// Bind port: preferred kepakai -> cari kosong berikutnya 8080-8180 (kontrak §1.1).
/// Ngirim port balik lewat state.port_tx, terus serve selamanya.
pub async fn serve(state: Arc<AppState>) {
    let (lo, hi) = config::port_range();
    let preferred = config::default_port();
    let mut candidates = vec![preferred];
    candidates.extend(lo..=hi);

    for port in candidates {
        let addr = SocketAddr::from(([0, 0, 0, 0], port));
        if let Ok(listener) = tokio::net::TcpListener::bind(&addr).await {
            api::set_bound_port(port);
            let _ = state.port_tx.send(port);
            let router =
                build_router(state.clone()).into_make_service_with_connect_info::<SocketAddr>();
            axum::serve(listener, router)
                .await
                .expect("server mati");
            return;
        }
    }
    eprintln!("Nggak ada port kosong di {}-{}", lo, hi);
    std::process::exit(1);
}
