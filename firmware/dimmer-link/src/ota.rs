//! Framing and checks of a firmware update over TCP. See docs/hardware_v1/dimmer_ota.md.
//!
//! 1. Dimmer sends the greeting: `MAGIC`, then a fresh random nonce.
//! 2. Host sends the header: `len` (u32, big-endian), SHA-256 of the image,
//!    HMAC-SHA256(key, nonce | len | SHA-256).
//! 3. Dimmer answers one `Reply` byte. After `Ok` the host sends `len` image bytes.
//! 4. Dimmer answers one `Reply` byte. After `Ok` it reboots into the new image.

use hmac::{Hmac, KeyInit, Mac};
use sha2::{Digest, Sha256};

pub const PORT: u16 = 3232;
pub const MAGIC: [u8; 5] = *b"DOTA1";
pub const NONCE_LEN: usize = 32;
pub const GREETING_LEN: usize = MAGIC.len() + NONCE_LEN;
pub const HEADER_LEN: usize = 4 + 32 + 32;
/// Size of one app slot in `partitions.csv`.
pub const MAX_IMAGE_LEN: u32 = 0x1E_0000;
/// Shortest shared key.
pub const MIN_KEY_LEN: usize = 16;

/// The host must send the whole header within this time.
pub const HEADER_TIMEOUT_MS: u32 = 5_000;
/// Longest gap between image bytes.
pub const IDLE_TIMEOUT_MS: u32 = 10_000;
/// Longest whole transfer.
pub const TRANSFER_TIMEOUT_MS: u32 = 120_000;

#[repr(u8)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reply {
    Ok = 0,
    BadKey = 1,
    BadLength = 2,
    /// The lamp is not off, or the update window is closing.
    Refused = 3,
    /// The image does not match its hash, or is not a valid app.
    BadImage = 4,
    Flash = 5,
}

/// A header that carries a valid HMAC.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Header {
    pub len: u32,
    pub sha256: [u8; 32],
}

pub fn greeting(nonce: &[u8; NONCE_LEN]) -> [u8; GREETING_LEN] {
    let mut out = [0; GREETING_LEN];
    out[..MAGIC.len()].copy_from_slice(&MAGIC);
    out[MAGIC.len()..].copy_from_slice(nonce);
    out
}

/// The key is checked first: an unknown host learns nothing else.
pub fn check_header(
    key: &[u8],
    nonce: &[u8; NONCE_LEN],
    header: &[u8; HEADER_LEN],
) -> Result<Header, Reply> {
    let (signed, tag) = header.split_at(36);
    if key.len() < MIN_KEY_LEN {
        return Err(Reply::BadKey);
    }
    let mut mac = Hmac::<Sha256>::new_from_slice(key).map_err(|_| Reply::BadKey)?;
    mac.update(nonce);
    mac.update(signed);
    // Constant-time compare.
    mac.verify_slice(tag).map_err(|_| Reply::BadKey)?;
    let len = u32::from_be_bytes([signed[0], signed[1], signed[2], signed[3]]);
    if len == 0 || len > MAX_IMAGE_LEN {
        return Err(Reply::BadLength);
    }
    let mut sha256 = [0; 32];
    sha256.copy_from_slice(&signed[4..]);
    Ok(Header { len, sha256 })
}

/// Counts and hashes the image while it is written to flash.
pub struct Image {
    header: Header,
    received: u32,
    hash: Sha256,
}

impl Image {
    pub fn new(header: Header) -> Self {
        Self {
            header,
            received: 0,
            hash: Sha256::new(),
        }
    }

    pub fn remaining(&self) -> u32 {
        self.header.len - self.received
    }

    /// Call before the write. More bytes than announced are an error.
    pub fn push(&mut self, chunk: &[u8]) -> Result<(), Reply> {
        if chunk.len() > self.remaining() as usize {
            return Err(Reply::BadLength);
        }
        self.received += chunk.len() as u32;
        self.hash.update(chunk);
        Ok(())
    }

    /// The boot slot may change only after this returns `Ok`.
    pub fn finish(self) -> Result<(), Reply> {
        if self.remaining() != 0 {
            return Err(Reply::BadLength);
        }
        if self.hash.finalize()[..] != self.header.sha256 {
            return Err(Reply::BadImage);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const KEY: &[u8] = b"0123456789abcdef";
    const NONCE: [u8; NONCE_LEN] = [7; NONCE_LEN];
    const IMAGE: &[u8] = b"image";

    fn hex(text: &str, out: &mut [u8]) {
        for (i, byte) in out.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&text[2 * i..2 * i + 2], 16).unwrap();
        }
    }

    /// The same vector is in tests/test_dimmer_ota.py.
    fn header() -> [u8; HEADER_LEN] {
        let mut out = [0; HEADER_LEN];
        hex(VECTOR, &mut out);
        out
    }

    const VECTOR: &str = "000000056105d6cc76af400325e94d588ce511be5bfdbb73b437dc51eca43917d7a43e3d86f802930c8079b06b8fc29448e28207f38184b452845ffa1620b5e41a63dc85";

    #[test]
    fn good_header_and_image_pass() {
        let parsed = check_header(KEY, &NONCE, &header()).unwrap();
        assert_eq!(parsed.len, 5);
        let mut image = Image::new(parsed);
        image.push(&IMAGE[..2]).unwrap();
        image.push(&IMAGE[2..]).unwrap();
        image.finish().unwrap();
    }

    #[test]
    fn wrong_key_nonce_or_byte_is_refused() {
        let bad = Err(Reply::BadKey);
        assert_eq!(check_header(b"0123456789abcdeF", &NONCE, &header()), bad);
        assert_eq!(check_header(b"short", &NONCE, &header()), bad);
        assert_eq!(check_header(KEY, &[8; NONCE_LEN], &header()), bad);
        for i in [0, 4, HEADER_LEN - 1] {
            let mut tampered = header();
            tampered[i] ^= 1;
            assert_eq!(check_header(KEY, &NONCE, &tampered), bad);
        }
    }

    #[test]
    fn oversize_or_empty_length_is_refused() {
        for len in [0, MAX_IMAGE_LEN + 1, u32::MAX] {
            let mut header = header();
            header[..4].copy_from_slice(&len.to_be_bytes());
            let mut mac = Hmac::<Sha256>::new_from_slice(KEY).unwrap();
            mac.update(&NONCE);
            mac.update(&header[..36]);
            header[36..].copy_from_slice(&mac.finalize().into_bytes());
            assert_eq!(check_header(KEY, &NONCE, &header), Err(Reply::BadLength));
        }
    }

    #[test]
    fn short_long_or_changed_image_is_refused() {
        let parsed = check_header(KEY, &NONCE, &header()).unwrap();
        let mut short = Image::new(parsed);
        short.push(b"imag").unwrap();
        assert_eq!(short.finish(), Err(Reply::BadLength));
        assert_eq!(Image::new(parsed).push(b"image!"), Err(Reply::BadLength));
        let mut changed = Image::new(parsed);
        changed.push(b"imagE").unwrap();
        assert_eq!(changed.finish(), Err(Reply::BadImage));
    }
}
