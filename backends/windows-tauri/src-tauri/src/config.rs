// config.rs — baca shared/constants.json (aturan #5: nggak boleh hardcode)
use serde_json::Value;
use std::sync::OnceLock;

static CONSTANTS: OnceLock<Value> = OnceLock::new();

pub fn constants() -> &'static Value {
    CONSTANTS.get_or_init(|| {
        let raw = include_str!("../../../../shared/constants.json");
        serde_json::from_str(raw).expect("shared/constants.json rusak")
    })
}

pub fn c_str(key: &str) -> String {
    constants()[key].as_str().unwrap_or_default().to_string()
}

pub fn c_i64(key: &str) -> i64 {
    constants()[key].as_i64().unwrap_or(0)
}

pub fn c_u64(key: &str) -> u64 {
    constants()[key].as_u64().unwrap_or(0)
}

pub fn version() -> String {
    c_str("version")
}

pub fn app_name() -> String {
    c_str("app")
}

pub fn contract_version() -> String {
    c_str("contract_version")
}

pub fn default_port() -> u16 {
    c_i64("default_port") as u16
}

pub fn port_range() -> (u16, u16) {
    (
        c_i64("port_range_min") as u16,
        c_i64("port_range_max") as u16,
    )
}

pub fn auth_methods() -> Vec<String> {
    constants()["auth_methods"]
        .as_array()
        .map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect())
        .unwrap_or_default()
}
