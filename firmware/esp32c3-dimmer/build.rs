use std::{env, fs};

/// Secrets for the Wi-Fi update. They come from the environment or from the gitignored
/// `ota.env`, never from the repository. Without them the firmware never starts the radio.
const KEYS: [&str; 3] = ["DIMMER_WIFI_SSID", "DIMMER_WIFI_PASS", "DIMMER_OTA_KEY"];

fn main() {
    embuild::espidf::sysenv::output();

    println!("cargo:rerun-if-changed=ota.env");
    let file = fs::read_to_string("ota.env").unwrap_or_default();
    let mut set = 0;
    for key in KEYS {
        println!("cargo:rerun-if-env-changed={key}");
        let from_file = || {
            file.lines()
                .filter_map(|line| line.split_once('='))
                .find(|(name, _)| name.trim() == key)
                .map(|(_, value)| value.to_string())
        };
        let value = env::var(key).ok().or_else(from_file);
        if let Some(value) = value.filter(|v| !v.is_empty()) {
            let min = match key {
                "DIMMER_WIFI_PASS" => 8,
                "DIMMER_OTA_KEY" => 16,
                _ => 1,
            };
            assert!(value.len() >= min, "{key} needs at least {min} characters");
            println!("cargo:rustc-env={key}={value}");
            set += 1;
        }
    }
    assert!(
        set == 0 || set == KEYS.len(),
        "set all of {KEYS:?} or none of them"
    );
}
