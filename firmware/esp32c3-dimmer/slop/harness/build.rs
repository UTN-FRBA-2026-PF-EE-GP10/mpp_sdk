//! Copies the real firmware `main.rs` so the host tests run its source, not a copy of it.
use std::{env, fs, path::PathBuf};

fn main() {
    let source = "../../src/main.rs";
    println!("cargo:rerun-if-changed={source}");
    let text: String = fs::read_to_string(source)
        .expect("read main.rs")
        .lines()
        // Inner docs cannot be included; the two hardware modules are replaced by stubs.
        .filter(|l| !l.starts_with("//!") && *l != "mod i2c_slave;" && *l != "mod ota;")
        .map(|l| format!("{l}\n"))
        .collect();
    let out = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR"));
    fs::write(out.join("fw.rs"), text).expect("write fw.rs");
}
