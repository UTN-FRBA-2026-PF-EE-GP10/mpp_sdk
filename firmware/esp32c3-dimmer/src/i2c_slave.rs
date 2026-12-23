//! I2C slave on the ESP-IDF v2 driver, with the glitch filter on. The driver leaves the
//! filter at zero, and then the slow SCL edges of the bus make it miss its own address.

use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, Ordering};

use anyhow::Result;
use dimmer_link::{COMMAND_LEN, I2C_ADDRESS};
use esp_idf_svc::hal::delay::BLOCK;
use esp_idf_svc::hal::task::queue::Queue;
use esp_idf_svc::sys::{self, esp};

const BUFFER_LEN: u32 = 128;
const SEND_TIMEOUT_MS: i32 = 5;
/// I2C_FIFO_CONF_REG of I2C0, and its TX FIFO reset bit.
const FIFO_CONF: *mut u32 = 0x6001_3018 as *mut u32;
const TX_FIFO_RST: u32 = 1 << 13;
/// I2C_FILTER_CFG_REG: SCL and SDA filters on, both ignore pulses up to 7 clock cycles.
const FILTER_CFG: *mut u32 = 0x6001_3050 as *mut u32;
const FILTER_7_CYCLES: u32 = 0x377;
/// I2C_CTR_REG and the bit that applies a new configuration.
const CTR: *mut u32 = 0x6001_3004 as *mut u32;
const CONF_UPDATE: u32 = 1 << 11;

/// A read that did not fit in the queue. SCL stays stretched, so it must still be answered.
static READ_PENDING: AtomicBool = AtomicBool::new(false);

#[derive(Clone, Copy)]
pub enum Event {
    /// One whole write transaction. `len` is the real length, even when it is too long.
    Write {
        bytes: [u8; COMMAND_LEN],
        len: usize,
    },
    /// The master wants to read. SCL stays stretched until [`I2cSlave::reply`].
    Read,
}

pub struct I2cSlave {
    handle: sys::i2c_slave_dev_handle_t,
    events: &'static Queue<Event>,
}

// SAFETY: the driver locks its own state, and only the owning task uses the handle.
unsafe impl Send for I2cSlave {}

impl I2cSlave {
    /// SDA is IO6 and SCL is IO7. The pull-ups are on the Pico board.
    pub fn new() -> Result<Self> {
        let events: &'static Queue<Event> = Box::leak(Box::new(Queue::new(8)));
        let mut config = sys::i2c_slave_config_t {
            i2c_port: 0,
            sda_io_num: sys::gpio_num_t_GPIO_NUM_6,
            scl_io_num: sys::gpio_num_t_GPIO_NUM_7,
            slave_addr: I2C_ADDRESS as u16,
            send_buf_depth: BUFFER_LEN,
            receive_buf_depth: BUFFER_LEN,
            ..Default::default()
        };
        config.clk_source = sys::soc_periph_i2c_clk_src_t_I2C_CLK_SRC_DEFAULT;
        let callbacks = sys::i2c_slave_event_callbacks_t {
            on_request: Some(on_request),
            on_receive: Some(on_receive),
        };
        let mut handle = std::ptr::null_mut();
        // SAFETY: the config lives for the call, and the queue is never freed.
        unsafe {
            esp!(sys::i2c_new_slave_device(&config, &mut handle))?;
            esp!(sys::i2c_slave_register_event_callbacks(
                handle,
                &callbacks,
                events as *const Queue<Event> as *mut c_void,
            ))?;
            FILTER_CFG.write_volatile(FILTER_7_CYCLES);
            CTR.write_volatile(CTR.read_volatile() | CONF_UPDATE);
        }
        Ok(Self { handle, events })
    }

    pub fn next(&self) -> Option<Event> {
        // A read is dropped only on a full queue, so the task is not blocked and gets here.
        if READ_PENDING.swap(false, Ordering::Relaxed) {
            return Some(Event::Read);
        }
        self.events.recv_front(BLOCK).map(|(event, _)| event)
    }

    pub fn reply(&self, data: &[u8]) {
        let mut written = 0;
        // SAFETY: SCL is stretched, so nothing is on the wire while the FIFO is reset.
        // A reset drops the bytes that an aborted read left behind.
        unsafe {
            let conf = FIFO_CONF.read_volatile();
            FIFO_CONF.write_volatile(conf | TX_FIFO_RST);
            FIFO_CONF.write_volatile(conf & !TX_FIFO_RST);
            let _ = sys::i2c_slave_write(
                self.handle,
                data.as_ptr(),
                data.len() as u32,
                &mut written,
                SEND_TIMEOUT_MS,
            );
        }
    }
}

/// Runs in the I2C interrupt.
unsafe extern "C" fn on_receive(
    _: sys::i2c_slave_dev_handle_t,
    data: *const sys::i2c_slave_rx_done_event_data_t,
    queue: *mut c_void,
) -> bool {
    let (data, queue) = unsafe { (&*data, &*(queue as *const Queue<Event>)) };
    let len = data.length as usize;
    let received = unsafe { std::slice::from_raw_parts(data.buffer, len) };
    let mut bytes = [0; COMMAND_LEN];
    let copied = len.min(COMMAND_LEN);
    bytes[..copied].copy_from_slice(&received[..copied]);
    queue
        .send_back(Event::Write { bytes, len }, 0)
        .unwrap_or(false)
}

/// Runs in the I2C interrupt.
unsafe extern "C" fn on_request(
    _: sys::i2c_slave_dev_handle_t,
    _: *const sys::i2c_slave_request_event_data_t,
    queue: *mut c_void,
) -> bool {
    let queue = unsafe { &*(queue as *const Queue<Event>) };
    queue.send_back(Event::Read, 0).unwrap_or_else(|_| {
        READ_PENDING.store(true, Ordering::Relaxed);
        false
    })
}
