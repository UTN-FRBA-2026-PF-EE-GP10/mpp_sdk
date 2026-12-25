//! Host tests of the dimmer firmware: the real `main.rs` on a fake clock, timer and GPIO.
#![allow(dead_code, non_camel_case_types, non_upper_case_globals, clippy::all)]

// `main.rs` says `esp_idf_svc::...`: that name points back to this crate.
extern crate self as esp_idf_svc;

pub mod sys;

pub mod log {
    pub struct EspLogger;
    impl EspLogger {
        pub fn initialize_default() {}
    }
}

mod fw {
    include!(concat!(env!("OUT_DIR"), "/fw.rs"));

    mod i2c_slave {
        pub enum Event {
            Write { bytes: [u8; 4], len: usize },
            Read,
        }
        pub struct I2cSlave;
        impl I2cSlave {
            pub fn new() -> anyhow::Result<Self> {
                Ok(Self)
            }
            pub fn next(&self) -> Option<Event> {
                None
            }
            pub fn reply(&self, _: &[u8]) {}
        }
    }

    mod ota {
        pub fn on_trial() -> bool {
            false
        }
        pub fn wanted() -> bool {
            false
        }
        pub fn spawn() -> anyhow::Result<()> {
            Ok(())
        }
    }

    #[cfg(test)]
    mod tests;
}
