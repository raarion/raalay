// main.rs — RaaLay Windows (Tauri 2 + axum).
//
// Alur: axum server jalan dulu di 0.0.0.0:<port> (kontrak §5.6), dapat port,
// issue host token, terus window Tauri dibuka ke
// http://127.0.0.1:<port>/?host_token=<token> — pola sama kayak Linux
// (docs ideas §3.2) biar frontend relatif-URL jalan utuh.
//
// Di Linux, crate ini jalan headless (tanpa tauri): server axum aja, buat
// dev/test. UI host tetap bisa dibuka dari browser.

mod api;
mod auth;
mod config;
mod files;
mod server;
mod ws;

#[cfg(windows)]
fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let root = transfer_root();
            std::fs::create_dir_all(&root).ok();
            let frontend_dir = resolve_frontend_dir();

            let (tx, rx) = std::sync::mpsc::channel::<u16>();
            let state = std::sync::Arc::new(api::AppState {
                root,
                frontend_dir,
                auth: auth::AuthManager::new(None),
                started_at: std::time::Instant::now(),
                hub: ws::WsHub::new(),
                port_tx: tx,
                host_ip: detect_host_ip(),
            });

            tauri::async_runtime::spawn(server::serve(state.clone()));
            let port = rx.recv().expect("server gagal bind port di range constants");

            // auto-login host (docs ideas §3.2): token via URL, frontend strip sendiri
            let (token, _exp) = state.auth.issue("host", "host");
            let url = format!("http://127.0.0.1:{}/?host_token={}", port, token);

            tauri::WebviewWindowBuilder::new(
                app,
                "main",
                tauri::WebviewUrl::External(url.parse().expect("url ngaco")),
            )
            .title("RaaLay")
            .inner_size(1000.0, 700.0)
            .build()
            .expect("window gagal bikin");
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("RaaLay gagal jalan");
}

#[cfg(windows)]
fn transfer_root() -> std::path::PathBuf {
    // ~/RaaLay (kontrak §2.2)
    let home = std::env::var("USERPROFILE").unwrap_or_else(|_| "C:".to_string());
    std::path::PathBuf::from(home)
        .join(&config::c_str("transfer_dir_name"))
}

#[cfg(windows)]
fn resolve_frontend_dir() -> std::path::PathBuf {
    // dev: repo root/frontend; release: folder di sebelah exe
    if let Ok(cwd) = std::env::current_dir() {
        for anc in cwd.ancestors() {
            let cand = anc.join("frontend");
            if cand.join("index.html").exists() {
                return cand;
            }
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            let cand = parent.join("frontend");
            if cand.join("index.html").exists() {
                return cand;
            }
        }
    }
    std::path::PathBuf::from("frontend")
}

#[cfg(windows)]
fn detect_host_ip() -> String {
    // UDP connect trick: nggak ngirim paket, cuma routing lookup
    use std::net::UdpSocket;
    for probe in ["10.255.255.255:1", "192.168.255.255:1", "172.16.255.255:1"] {
        if let Ok(s) = UdpSocket::bind("0.0.0.0:0") {
            if s.connect(probe).is_ok() {
                if let Ok(addr) = s.local_addr() {
                    if !addr.ip().is_loopback() {
                        return addr.ip().to_string();
                    }
                }
            }
        }
    }
    "127.0.0.1".to_string()
}

// ---- Linux headless (dev/test): server axum aja ----
#[cfg(not(windows))]
fn main() {
    eprintln!("RaaLay Windows backend: di Linux jalan headless (server aja, tanpa UI).");
    let root = std::path::PathBuf::from(
        std::env::var("RAALAY_DIR")
            .unwrap_or_else(|_| format!("{}/{}", std::env::var("HOME").unwrap_or_default(), config::c_str("transfer_dir_name"))),
    );
    std::fs::create_dir_all(&root).ok();
    let frontend_dir = std::path::PathBuf::from(
        std::env::var("RAALAY_FRONTEND").unwrap_or_else(|_| resolve_frontend_linux()),
    );

    let (tx, _rx) = std::sync::mpsc::channel::<u16>();
    let state = std::sync::Arc::new(api::AppState {
        root,
        frontend_dir,
        auth: auth::AuthManager::new(std::env::var("RAALAY_PASSWORD").ok()),
        started_at: std::time::Instant::now(),
        hub: ws::WsHub::new(),
        port_tx: tx,
        host_ip: "127.0.0.1".to_string(),
    });

    let rt = tokio::runtime::Runtime::new().expect("runtime gagal");
    rt.block_on(async move {
        tokio::spawn(server::serve(state.clone()));
        // tunggu port terbind lalu tampil info
        loop {
            if api::get_bound_port() != 0 {
                break;
            }
            tokio::time::sleep(std::time::Duration::from_millis(50)).await;
        }
        let port = api::get_bound_port();
        let (token, _) = state.auth.issue("host", "host");
        println!("RaaLay v{} headless jalan.", config::version());
        println!("  UI host      : http://127.0.0.1:{}/?host_token={}", port, token);
        println!("  Transfer root: {:?}", state.root);
        println!("  Password     : {}", state.auth.password);
        tokio::signal::ctrl_c().await.ok();
        state.hub.shutdown_all();
    });
}

#[cfg(not(windows))]
fn resolve_frontend_linux() -> String {
    if let Ok(cwd) = std::env::current_dir() {
        for anc in cwd.ancestors() {
            let cand = anc.join("frontend");
            if cand.join("index.html").exists() {
                return cand.to_string_lossy().to_string();
            }
        }
    }
    "frontend".to_string()
}