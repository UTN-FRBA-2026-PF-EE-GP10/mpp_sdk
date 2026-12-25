//! The few ESP-IDF calls of `main.rs`, on a clock that only the test moves.
use std::ffi::{c_char, c_void};
use std::sync::Mutex;

pub type esp_err_t = i32;
pub const ESP_ERR_INVALID_STATE: esp_err_t = 0x103;

macro_rules! esp_check {
    ($e:expr) => {
        match $e {
            0 => Ok(()),
            code => Err(std::io::Error::other(format!("esp error {code}"))),
        }
    };
}
pub(crate) use esp_check as esp;

pub struct World {
    pub now_us: i64,
    /// Due time of the one-shot firing timer, if armed.
    pub timer_due: Option<i64>,
    /// Level of the zero-cross input.
    pub zc_high: bool,
    /// `(time, pin)` of every rising edge on an output.
    pub rising: Vec<(i64, i32)>,
}

pub static WORLD: Mutex<World> = Mutex::new(World {
    now_us: 0,
    timer_due: None,
    zc_high: false,
    rising: Vec::new(),
});

pub fn world() -> std::sync::MutexGuard<'static, World> {
    WORLD.lock().unwrap_or_else(|e| e.into_inner())
}

pub unsafe fn esp_timer_get_time() -> i64 {
    world().now_us
}

pub unsafe fn gpio_set_level(pin: i32, level: u32) -> esp_err_t {
    let mut w = world();
    if level == 1 {
        let now = w.now_us;
        w.rising.push((now, pin));
    }
    0
}

pub unsafe fn gpio_get_level(_pin: i32) -> i32 {
    world().zc_high as i32
}

pub unsafe fn esp_rom_delay_us(us: u32) {
    world().now_us += us as i64;
}

pub struct esp_timer;
pub type esp_timer_handle_t = *mut esp_timer;

/// Like ESP-IDF: starting a timer that is already running fails and keeps the old due time.
pub unsafe fn esp_timer_start_once(_: esp_timer_handle_t, timeout_us: u64) -> esp_err_t {
    let mut w = world();
    if w.timer_due.is_some() {
        return ESP_ERR_INVALID_STATE;
    }
    w.timer_due = Some(w.now_us + timeout_us as i64);
    0
}

pub unsafe fn esp_timer_stop(_: esp_timer_handle_t) -> esp_err_t {
    match world().timer_due.take() {
        Some(_) => 0,
        None => ESP_ERR_INVALID_STATE,
    }
}

pub struct esp_timer_create_args_t {
    pub callback: Option<unsafe extern "C" fn(*mut c_void)>,
    pub arg: *mut c_void,
    pub dispatch_method: u32,
    pub name: *const c_char,
    pub skip_unhandled_events: bool,
}

pub unsafe fn esp_timer_create(
    _: *const esp_timer_create_args_t,
    _: *mut esp_timer_handle_t,
) -> esp_err_t {
    0
}

pub struct gpio_config_t {
    pub pin_bit_mask: u64,
    pub mode: u32,
    pub pull_up_en: u32,
    pub pull_down_en: u32,
    pub intr_type: u32,
}

pub const gpio_mode_t_GPIO_MODE_INPUT: u32 = 1;
pub const gpio_mode_t_GPIO_MODE_OUTPUT: u32 = 2;
pub const gpio_pullup_t_GPIO_PULLUP_DISABLE: u32 = 0;
pub const gpio_pullup_t_GPIO_PULLUP_ENABLE: u32 = 1;
pub const gpio_pulldown_t_GPIO_PULLDOWN_DISABLE: u32 = 0;
pub const gpio_pulldown_t_GPIO_PULLDOWN_ENABLE: u32 = 1;
pub const gpio_int_type_t_GPIO_INTR_DISABLE: u32 = 0;
pub const gpio_int_type_t_GPIO_INTR_ANYEDGE: u32 = 3;
pub const esp_timer_dispatch_t_ESP_TIMER_TASK: u32 = 0;

pub unsafe fn gpio_config(_: *const gpio_config_t) -> esp_err_t {
    0
}
pub unsafe fn gpio_install_isr_service(_: i32) -> esp_err_t {
    0
}
pub unsafe fn gpio_isr_handler_add(
    _: i32,
    _: Option<unsafe extern "C" fn(*mut c_void)>,
    _: *mut c_void,
) -> esp_err_t {
    0
}
pub unsafe fn esp_task_wdt_add(_: *mut c_void) -> esp_err_t {
    0
}
pub unsafe fn esp_task_wdt_reset() -> esp_err_t {
    0
}
pub unsafe fn esp_restart() {}
pub fn link_patches() {}
