// build.rs — tauri-build hanya di Windows (UI host); Linux headless skip
#[cfg(windows)]
fn main() {
    tauri_build::build();
}

#[cfg(not(windows))]
fn main() {
    // tanpa tauri di Linux: nggak ada artefak bundle yang perlu digenerate
}
