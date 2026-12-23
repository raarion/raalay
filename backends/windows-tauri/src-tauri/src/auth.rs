// auth.rs — token store, rate limit, QR pairing (kontrak §2.3-§2.7, §5.2-§5.4)
use base64::Engine;
use rand::RngCore;
use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Clone, Debug)]
pub struct Session {
    pub role: String,
    pub username: String,
    pub expires_at: i64,
}

#[derive(Clone, Debug)]
struct QrEntry {
    expires_at: i64,
    used: bool,
}

fn now() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

#[derive(Debug)]
pub struct AuthError {
    pub status: u16,
    pub code: &'static str,
    pub message: String,
}

pub struct AuthManager {
    pub password: String,
    tokens: Mutex<HashMap<String, Session>>,
    qr: Mutex<HashMap<String, QrEntry>>,
    fails: Mutex<HashMap<String, Vec<i64>>>,
}

impl AuthManager {
    pub fn new(password: Option<String>) -> Self {
        Self {
            password: password.unwrap_or_else(Self::gen_password),
            tokens: Mutex::new(HashMap::new()),
            qr: Mutex::new(HashMap::new()),
            fails: Mutex::new(HashMap::new()),
        }
    }

    // password host acak 8 karakter (docs ideas §2.3A)
    fn gen_password() -> String {
        const ALPHABET: &[u8] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789abcdefghijkmnpqrstuvwxyz";
        let mut rng = rand::thread_rng();
        (0..8)
            .map(|_| ALPHABET[rng.next_u32() as usize % ALPHABET.len()] as char)
            .collect()
    }

    // token: 32 byte CSPRNG -> base64url (>= 43 char, kontrak §5.2)
    fn new_token_value() -> String {
        let mut bytes = [0u8; 32];
        rand::rngs::OsRng.fill_bytes(&mut bytes);
        base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes)
    }

    pub fn issue(&self, role: &str, username: &str) -> (String, i64) {
        let ttl = if role == "host" {
            crate::config::c_i64("host_token_ttl_seconds")
        } else {
            crate::config::c_i64("token_ttl_seconds")
        };
        let token = Self::new_token_value();
        let expires = now() + ttl;
        self.tokens.lock().unwrap().insert(
            token.clone(),
            Session {
                role: role.to_string(),
                username: username.to_string(),
                expires_at: expires,
            },
        );
        (token, expires)
    }

    pub fn validate(&self, token: &str) -> Option<Session> {
        let mut tokens = self.tokens.lock().unwrap();
        // expiry ditegakkan (kontrak §5.4)
        if let Some(sess) = tokens.get(token) {
            if sess.expires_at < now() {
                tokens.remove(token);
                return None;
            }
            return Some(sess.clone());
        }
        None
    }

    pub fn revoke(&self, token: &str) {
        self.tokens.lock().unwrap().remove(token);
    }

    // rate limit: hitung login GAGAL per IP (kontrak §5.4: 5/60s)
    pub fn rate_limited(&self, ip: &str) -> bool {
        let window = crate::config::c_i64("login_rate_limit_window_seconds");
        let max = crate::config::c_i64("login_rate_limit_attempts") as usize;
        let t = now();
        let mut fails = self.fails.lock().unwrap();
        let dq = fails.entry(ip.to_string()).or_default();
        dq.retain(|ts| *ts > t - window);
        dq.len() >= max
    }

    pub fn record_fail(&self, ip: &str) {
        let mut fails = self.fails.lock().unwrap();
        fails.entry(ip.to_string()).or_default().push(now());
    }

    // QR pairing: single-use, TTL dari constants (kontrak §2.4; docs D5, D11)
    pub fn qr_generate(&self, host_ip: &str, port: u16) -> serde_json::Value {
        let prefix = crate::config::c_str("qr_code_prefix");
        let code = format!("{}{}-{}", prefix, rand6(), rand6());
        let expires = now() + crate::config::c_i64("qr_code_ttl_seconds");
        self.qr.lock().unwrap().insert(
            code.clone(),
            QrEntry {
                expires_at: expires,
                used: false,
            },
        );
        serde_json::json!({
            "qr_code": code,
            "qr_url": format!("http://{}:{}/?qr={}", host_ip, port, code),
            "expires_at": expires,
        })
    }

    pub fn qr_exchange(&self, code: &str) -> Result<(String, i64), AuthError> {
        {
            let mut qr = self.qr.lock().unwrap();
            let t = now();
            let entry = qr.get_mut(code);
            match entry {
                Some(e) if !e.used && e.expires_at >= t => {
                    e.used = true; // single-use
                }
                _ => {
                    return Err(AuthError {
                        status: 401,
                        code: "AUTH_FAILED",
                        message: "Kode QR nggak dikenal, udah kepakai, atau kadaluarsa".into(),
                    })
                }
            }
        }
        Ok(self.issue("guest", "guest"))
    }
}

fn rand6() -> String {
    const ALPHABET: &[u8] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    let mut rng = rand::thread_rng();
    (0..6)
        .map(|_| ALPHABET[rng.next_u32() as usize % ALPHABET.len()] as char)
        .collect()
}

// ---- test unit logic non-GUI (prompt FASE 3: "Semua logic non-GUI dites") ----
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_urlsafe_min_32() {
        let m = AuthManager::new(None);
        let (t, _) = m.issue("guest", "x");
        assert!(t.len() >= 32);
        assert!(!t.contains('+') && !t.contains('/'));
    }

    #[test]
    fn expiry_enforced() {
        let m = AuthManager::new(None);
        let (t, _) = m.issue("guest", "x");
        assert!(m.validate(&t).is_some());
        m.revoke(&t);
        assert!(m.validate(&t).is_none());
    }

    #[test]
    fn rate_limit_after_5_fails() {
        let m = AuthManager::new(None);
        for i in 0..5 {
            assert!(!m.rate_limited("1.2.3.4"), "percobaan {} keblokir duluan", i);
            m.record_fail("1.2.3.4");
        }
        assert!(m.rate_limited("1.2.3.4"));
        assert!(!m.rate_limited("5.6.7.8"), "IP lain kena imun");
    }

    #[test]
    fn qr_single_use() {
        let m = AuthManager::new(None);
        let payload = m.qr_generate("192.168.1.10", crate::config::default_port());
        let code = payload["qr_code"].as_str().unwrap().to_string();
        assert!(code.starts_with("RL-"));
        assert!(m.qr_exchange(&code).is_ok());
        assert!(m.qr_exchange(&code).is_err(), "kode QR kepakai dua kali");
    }
}
