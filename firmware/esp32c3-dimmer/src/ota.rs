//! Firmware update over Wi-Fi, the only thing the radio does. It has no command for the lamp.
//! The frames are in `dimmer_link::ota`, the lamp interlock in `dimmer_link::interlock`.

use std::io::{ErrorKind, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::ptr;
use std::thread;
use std::time::Duration;

use anyhow::{bail, Result};
use dimmer_link::interlock::{Radio, WINDOW_MS};
use dimmer_link::ota::{
    check_header, greeting, Header, Image, Reply, HEADER_LEN, HEADER_TIMEOUT_MS, IDLE_TIMEOUT_MS,
    NONCE_LEN, PORT, TRANSFER_TIMEOUT_MS,
};
use esp_idf_svc::eventloop::EspSystemEventLoop;
use esp_idf_svc::hal::peripherals::Peripherals;
use esp_idf_svc::handle::RawHandle;
use esp_idf_svc::sys::{self, esp};
use esp_idf_svc::wifi::{ClientConfiguration, Configuration, EspWifi};
use log::{info, warn};

use crate::{begin_update, now_ms, radio};

const SSID: Option<&str> = option_env!("DIMMER_WIFI_SSID");
const PASS: Option<&str> = option_env!("DIMMER_WIFI_PASS");
const KEY: Option<&str> = option_env!("DIMMER_OTA_KEY");

/// 8.5 dBm, in units of 0.25 dBm.
const TX_POWER: i8 = 34;
const RECONNECT_MS: u32 = 5_000;
/// Uptime before a new image may confirm itself: longer than the task watchdog, so a
/// hung main loop rolls back.
const CONFIRM_AFTER_MS: u32 = 10_000;

/// True when the build has the secrets and the last reset was not a brownout, which the
/// radio itself could have caused.
pub fn wanted() -> bool {
    KEY.is_some()
        // SAFETY: no arguments, reads the reset cause.
        && unsafe { sys::esp_reset_reason() } != sys::esp_reset_reason_t_ESP_RST_BROWNOUT
}

/// True when the bootloader runs this image on trial.
pub fn on_trial() -> bool {
    let mut state = 0;
    // SAFETY: the running partition always exists, and `state` outlives the call.
    let result = unsafe {
        sys::esp_ota_get_state_partition(sys::esp_ota_get_running_partition(), &mut state)
    };
    result == sys::ESP_OK && state == sys::esp_ota_img_states_t_ESP_OTA_IMG_PENDING_VERIFY
}

/// Runs until the window closes. Call only after `Interlock::open`.
pub fn spawn() -> Result<()> {
    thread::Builder::new().stack_size(8192).spawn(|| {
        if let Err(e) = serve() {
            warn!("update: {e:#}");
        }
        // `serve` has dropped the driver, so the radio is down.
        radio().stopped();
        info!("update window closed, Wi-Fi off");
    })?;
    Ok(())
}

fn closing() -> bool {
    if now_ms() >= WINDOW_MS {
        radio().close();
    }
    radio().radio() == Radio::Closing
}

fn serve() -> Result<()> {
    let (Some(ssid), Some(pass), Some(key)) = (SSID, PASS, KEY) else {
        return Ok(());
    };
    let modem = Peripherals::take()?.modem;
    let mut wifi = EspWifi::new(modem, EspSystemEventLoop::take()?, None)?;
    // SAFETY: the netif lives as long as `wifi`, and the name is copied.
    esp!(unsafe {
        sys::esp_netif_set_hostname(wifi.sta_netif().handle(), c"esp32-dimmer".as_ptr())
    })?;
    wifi.set_configuration(&Configuration::Client(ClientConfiguration {
        ssid: ssid.try_into().ok().unwrap_or_default(),
        password: pass.try_into().ok().unwrap_or_default(),
        ..Default::default()
    }))?;
    wifi.start()?;
    // SAFETY: the driver is started.
    esp!(unsafe { sys::esp_wifi_set_max_tx_power(TX_POWER) })?;

    let mut listener: Option<TcpListener> = None;
    let mut connect_at = None;
    while !closing() {
        thread::sleep(Duration::from_millis(100));
        if !wifi.is_up()? {
            if connect_at.is_none_or(|at| now_ms().wrapping_sub(at) >= RECONNECT_MS) {
                connect_at = Some(now_ms());
                if let Err(e) = wifi.connect() {
                    warn!("update: connect: {e}");
                }
            }
            continue;
        }
        if listener.is_none() {
            let new = TcpListener::bind(("0.0.0.0", PORT))?;
            new.set_nonblocking(true)?;
            info!(
                "update: listening on {}:{PORT}",
                wifi.sta_netif().get_ip_info()?.ip
            );
            listener = Some(new);
        }
        if radio().unconfirmed() {
            if now_ms() < CONFIRM_AFTER_MS {
                continue;
            }
            // Wi-Fi and the listener work, so the next update can reach this image.
            // SAFETY: no arguments.
            esp!(unsafe { sys::esp_ota_mark_app_valid_cancel_rollback() })?;
            radio().confirm();
            info!("update: new image confirmed");
        }
        match listener.as_ref().map(TcpListener::accept) {
            Some(Ok((stream, peer))) => {
                info!("update: client {peer}");
                if let Err(e) = session(stream, key.as_bytes()) {
                    warn!("update: {e:#}");
                }
                radio().end_update();
            }
            Some(Err(e)) if e.kind() != ErrorKind::WouldBlock => return Err(e.into()),
            _ => {}
        }
    }
    Ok(())
}

/// Reads at least one byte before `deadline_ms`. The socket has a 1 s read timeout.
fn read_some(stream: &mut TcpStream, buf: &mut [u8], deadline_ms: u32) -> Result<usize> {
    let idle = now_ms() + IDLE_TIMEOUT_MS;
    loop {
        match stream.read(buf) {
            Ok(0) => bail!("connection closed"),
            Ok(n) if now_ms() < deadline_ms => return Ok(n),
            Ok(_) => bail!("timeout"),
            Err(e) if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => {
                if now_ms() >= deadline_ms.min(idle) || radio().radio() == Radio::Closing {
                    bail!("timeout");
                }
            }
            Err(e) => return Err(e.into()),
        }
    }
}

fn reply(stream: &mut TcpStream, code: Reply) -> Result<()> {
    stream.write_all(&[code as u8])?;
    Ok(())
}

fn refuse(mut stream: TcpStream, code: Reply) -> Result<()> {
    reply(&mut stream, code)?;
    bail!("refused: {code:?}")
}

/// One client. On success it reboots and does not return.
fn session(mut stream: TcpStream, key: &[u8]) -> Result<()> {
    stream.set_nonblocking(false)?;
    stream.set_read_timeout(Some(Duration::from_secs(1)))?;
    stream.set_write_timeout(Some(Duration::from_secs(5)))?;

    let mut nonce = [0u8; NONCE_LEN];
    // SAFETY: fills exactly the buffer. The radio is on, so the numbers are random.
    unsafe { sys::esp_fill_random(nonce.as_mut_ptr().cast(), NONCE_LEN) };
    stream.write_all(&greeting(&nonce))?;

    let deadline = now_ms() + HEADER_TIMEOUT_MS;
    let mut header = [0u8; HEADER_LEN];
    let mut got = 0;
    while got < HEADER_LEN {
        got += read_some(&mut stream, &mut header[got..], deadline)?;
    }
    let header = match check_header(key, &nonce, &header) {
        Ok(header) => header,
        Err(code) => return refuse(stream, code),
    };
    if !begin_update() {
        return refuse(stream, Reply::Refused);
    }
    reply(&mut stream, Reply::Ok)?;
    info!("update: receiving {} bytes", header.len);
    if let Err((code, e)) = flash(&mut stream, header) {
        let _ = reply(&mut stream, code);
        return Err(e);
    }
    // The new image boots next in any case, so a lost reply must not stop the reboot.
    let _ = reply(&mut stream, Reply::Ok);
    drop(stream);
    info!("update: done, rebooting");
    thread::sleep(Duration::from_secs(1));
    // SAFETY: never returns. The lamp is off and on-commands were refused.
    unsafe { sys::esp_restart() }
}

/// Writes the image to the idle slot and, only if it is whole and correct, boots it next.
fn flash(stream: &mut TcpStream, header: Header) -> Result<(), (Reply, anyhow::Error)> {
    let failed = |e: sys::EspError| (Reply::Flash, e.into());
    // SAFETY: a null start means "after the running slot".
    let slot = unsafe { sys::esp_ota_get_next_update_partition(ptr::null()) };
    if slot.is_null() {
        let e = anyhow::anyhow!("no second app slot: flash the partition table over USB");
        return Err((Reply::Flash, e));
    }
    let mut handle = 0;
    // Erase sector by sector: one long erase would starve the watchdog.
    // SAFETY: `slot` is a valid partition and `handle` outlives the call.
    esp!(unsafe {
        sys::esp_ota_begin(slot, sys::OTA_WITH_SEQUENTIAL_WRITES as usize, &mut handle)
    })
    .map_err(failed)?;

    let mut receive = || -> Result<(), (Reply, anyhow::Error)> {
        let deadline = now_ms() + TRANSFER_TIMEOUT_MS;
        let mut image = Image::new(header);
        let mut buf = vec![0u8; 1024];
        while image.remaining() > 0 {
            let want = buf.len().min(image.remaining() as usize);
            let n =
                read_some(stream, &mut buf[..want], deadline).map_err(|e| (Reply::BadLength, e))?;
            image
                .push(&buf[..n])
                .map_err(|code| (code, anyhow::anyhow!("{code:?}")))?;
            // SAFETY: `buf` holds `n` valid bytes.
            esp!(unsafe { sys::esp_ota_write(handle, buf.as_ptr().cast(), n) }).map_err(failed)?;
        }
        image
            .finish()
            .map_err(|code| (code, anyhow::anyhow!("{code:?}")))
    };
    if let Err(e) = receive() {
        // SAFETY: the handle is open and not used again.
        unsafe { sys::esp_ota_abort(handle) };
        return Err(e);
    }
    // `esp_ota_end` checks the app image format and its own checksum, and frees the handle.
    // SAFETY: the handle is open and not used again.
    esp!(unsafe { sys::esp_ota_end(handle) }).map_err(|e| (Reply::BadImage, e.into()))?;
    // SAFETY: `slot` is a valid partition.
    esp!(unsafe { sys::esp_ota_set_boot_partition(slot) }).map_err(failed)
}
