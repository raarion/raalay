// ws.rs — WebSocket hub + koneksi (kontrak §4)
use axum::extract::ws::{CloseFrame, Message, WebSocket};
use tokio::sync::mpsc;
use std::sync::{Arc, Mutex};

pub type SharedClients = Arc<Mutex<Vec<mpsc::UnboundedSender<Message>>>>;

pub struct WsHub {
    clients: SharedClients,
}

impl WsHub {
    pub fn new() -> Self {
        Self {
            clients: Arc::new(Mutex::new(Vec::new())),
        }
    }

    pub fn shared(&self) -> SharedClients {
        self.clients.clone()
    }

    pub fn broadcast(&self, event: &str, data: serde_json::Value) {
        let payload = Message::Text(serde_json::json!({"event": event, "data": data}).to_string());
        let mut clients = self.clients.lock().unwrap();
        clients.retain(|tx| tx.send(payload.clone()).is_ok());
    }

    pub fn shutdown_all(&self) {
        // kontrak §4.3: server shutdown -> close code 1001
        let mut clients = self.clients.lock().unwrap();
        for tx in clients.drain(..) {
            let _ = tx.send(Message::Close(Some(CloseFrame {
                code: 1001,
                reason: "server shutdown".into(),
            })));
        }
    }
}

/// Loop satu koneksi WS: ping -> pong (kontrak §4.2), plus broadcast masuk.
pub async fn run_connection(mut socket: WebSocket, clients: SharedClients) {
    let (tx, mut rx) = mpsc::unbounded_channel::<Message>();
    clients.lock().unwrap().push(tx);

    loop {
        tokio::select! {
            msg = socket.recv() => {
                match msg {
                    Some(Ok(Message::Text(text))) => {
                        if let Ok(obj) = serde_json::from_str::<serde_json::Value>(&text) {
                            if obj.get("action").and_then(|a| a.as_str()) == Some("ping") {
                                let reply =
                                    Message::Text(serde_json::json!({"event": "pong"}).to_string());
                                if socket.send(reply).await.is_err() {
                                    break;
                                }
                            }
                            // action lain (subscribe dll): diabaikan
                        }
                    }
                    Some(Ok(Message::Close(_))) | None => break,
                    Some(Ok(_)) => {}
                    Some(Err(_)) => break,
                }
            }
            out = rx.recv() => {
                match out {
                    Some(msg) => {
                        if socket.send(msg).await.is_err() {
                            break;
                        }
                    }
                    None => break,
                }
            }
        }
    }
    // sender koneksi ini mati; retain ngebuang yang udah closed saat broadcast berikutnya
    clients.lock().unwrap().retain(|c| !c.is_closed());
}
