//! PIO-based SPI slave for the RP2040.
//!
//! The PL022 in slave mode reliably emits only one byte per CS-low period on
//! the RP2040, which breaks multi-byte transactions from a normal SPI master.
//! This module replaces it with a PIO state machine that handles arbitrary
//! multi-byte frames with CS held continuously low.
//!
//! TX uses a DMA channel to feed the TX FIFO via hardware DREQ — no embassy
//! scheduler involvement mid-frame, so there is no FIFO underrun even at 8 MHz
//! with frames longer than the 4-word FIFO depth.
//!
//! Hardcoded wiring (must match the RPi → Pico cabling):
//!   GPIO10 = SCK   (input)
//!   GPIO11 = MISO  (output, slave drives)
//!   GPIO12 = MOSI  (input)
//!   GPIO13 = CS    (input, active low)
//!
//! Mode 0 (CPOL=0, CPHA=0), MSB-first, 8-bit frames.
//!
//! Frame recovery: a short/aborted frame (fewer than 96 SCK edges) can
//! leave the state machine's bit alignment out of sync with no built-in
//! way back. `spi_pio_task` bounds each frame with a timeout and, only on
//! that (rare) failure, forces the state machine back to a clean start via
//! `resync()`. This is deliberately NOT done after every successful frame;
//! see `spi_pio_task`'s doc comment for why routine CPU-side resyncing
//! turned out to corrupt the PIO's own IRQ-driven RX wakeup on target
//! hardware.

use core::pin::pin;
use embassy_futures::join::join;
use embassy_rp::dma;
use embassy_rp::peripherals::{PIN_10, PIN_11, PIN_12, PIN_13, PIO0};
use embassy_rp::pio::program::pio_asm;
use embassy_rp::pio::{Config, Direction, InterruptHandler, Pio, ShiftDirection, StateMachine};
use embassy_rp::{Peri, bind_interrupts};
use embassy_time::{Duration, Instant, with_timeout};
use portable_atomic::Ordering;
use safety_checks::{TrackerStop, current_fields};

use crate::dimmer::{self, StatusReply};
use crate::mode_curve_tracer::{
    self, SweepProgress, SweepResult, TRACER_SWEEP_POINTS, TracerCommand,
};
use crate::mode_tracker::{self, TrackerReply};
use crate::{
    DUTY, FIRMWARE_MODE, FirmwareMode, MEAS_ADC_VOUT_MV, MEAS_I_CMA, MEAS_T_CC, MEAS_V_MV,
    PACKET_COUNT,
};

bind_interrupts!(pub struct PioIrqs {
    PIO0_IRQ_0 => InterruptHandler<PIO0>;
});

pub const FRAME_LEN: usize = 12;

// Curve-tracer bulk-read protocol: a distinct, larger SPI transaction
// for fetching sweep results (mode_curve_tracer.rs), kept separate from
// the steady FRAME_LEN telemetry frame it rides alongside. See
// spi_pio_task's doc comment for the full three-step protocol.

/// Command indicating the master is sending a duty update and requesting a fresh measurement cycle.
pub const CMD_SET_DUTY: u8 = 0x01;
/// Command asking for the single settled measurement value.
#[allow(dead_code)]
pub const CMD_READ_MEASUREMENT: u8 = 0x02;

/// Dynamic configuration commands (matching mpp_sdk.io.spi_mcu)
pub const CMD_SET_CONFIG_JUMPERS: u8 = 0xC1;
pub const CMD_SET_CONFIG_MAX31865: u8 = 0xC2;
pub const CMD_SET_CONFIG_CUTOFF_I: u8 = 0xC3;
pub const CMD_SET_CONFIG_CUTOFF_V: u8 = 0xC4;
pub const CMD_SET_CONFIG_PSU: u8 = 0xC5;
pub const CMD_SET_CONFIG_PSU_TARGET: u8 = 0xC6;
pub const CMD_SET_CONFIG_FIXED_DUTY: u8 = 0xC7;
pub const CMD_SET_CONFIG_RON: u8 = 0xC8;
pub const CMD_RESET_CUTOFF: u8 = 0xC9;
/// Starts the on-board AEE. The payload is the first duty in permille.
/// Acked like the config commands.
const CMD_START_TRACKER: u8 = 0xCA;
/// Asks for the last step of the on-board tracker.
const CMD_TRACKER_STATUS: u8 = 0xE2;
/// First byte of the `CMD_TRACKER_STATUS` reply.
const TRACKER_MAGIC: u8 = 0xE2;

/// Bits of MISO byte 10, covered by the frame checksum. Old hosts read only
/// bit 0, so the others are safe to add.
const STATUS_SETTLED: u8 = 0x01;
/// Tells the host that this firmware answers config commands. Without it a
/// host cannot tell an old firmware from a lost command.
const STATUS_CONFIG_ACK: u8 = 0x02;
/// Set on the bulk-dump ack of a sweep that a safety abort cut short.
const STATUS_SWEEP_ABORTED: u8 = 0x04;
/// The two bits below carry the board state. Old firmware leaves all three at
/// 0, so without this marker the host must not read them.
const STATUS_STATE_VALID: u8 = 0x08;
/// The gate PWM is at 0 duty.
const STATUS_GATE_OFF: u8 = 0x10;
/// The tracer relay is released: the panel is on the SEPIC input.
const STATUS_RELAY_RELEASED: u8 = 0x20;

/// State bits of MISO byte 10.
fn state_bits() -> u8 {
    let mut bits = STATUS_STATE_VALID;
    if crate::GATE_OFF.load(Ordering::Relaxed) {
        bits |= STATUS_GATE_OFF;
    }
    if !crate::RELAY_ENGAGED.load(Ordering::Relaxed) {
        bits |= STATUS_RELAY_RELEASED;
    }
    bits
}

/// ACK byte for the config frame just received: `CONFIG_ACK | (cmd & 0x0F)`,
/// plus `CONFIG_ACK_REFUSED`. Bit 7 stays clear: it means "bulk dump ready".
const CONFIG_ACK: u8 = 0x40;
const CONFIG_ACK_REFUSED: u8 = 0x20;
/// Dimmer commands, see docs/hardware_v1/dimmer_link.md.
const CMD_DIMMER_SET: u8 = 0xD1;
const CMD_DIMMER_STATUS: u8 = 0xD2;
/// First byte of the `CMD_DIMMER_STATUS` reply.
const DIMMER_MAGIC: u8 = 0xD2;

/// MOSI command value (one of the 9 spare bytes, index 3) requesting a
/// bulk-dump; unlikely to appear from a zeroed/uninitialized buffer.
const CMD_REQUEST_BULK_DUMP: u8 = 0xB1;
/// Starts a curve-tracer sweep - forwarded to
/// `mode_curve_tracer::curve_tracer_task` via `TRACER_COMMAND`, same
/// checksum protection as `CMD_REQUEST_BULK_DUMP`.
const CMD_START_SWEEP: u8 = 0xB2;
/// Explicitly releases the curve-tracer relay - the relay no longer
/// auto-releases at the end of a sweep, see
/// `mode_curve_tracer::CurveTracer::release_relay`.
const CMD_RELEASE_RELAY: u8 = 0xB3;
/// Requests one `SweepProgress` snapshot, published in the *next*
/// exchange's MISO (see `BulkState::SendProgress`'s doc comment) - not a
/// `TracerCommand`, since it doesn't go to `curve_tracer_task` at all,
/// only reads a value that task already publishes as a side effect of
/// `run_sweep`.
const CMD_STREAM_POLL: u8 = 0xB4;
/// Replays a curve stored in the firmware instead of sweeping a real
/// panel - see `mode_curve_tracer::run_demo_sweep`. One byte per stored
/// curve, so the Pi picks which without a second field.
const CMD_DEMO_SWEEP_DIM: u8 = 0xB5;
const CMD_DEMO_SWEEP_BRIGHT: u8 = 0xB6;
/// Sentinel `SweepProgress.index` meaning "no sweep has ever run yet" -
/// distinct from every real index (`0..TRACER_SWEEP_POINTS`, well under
/// `u8::MAX`).
const PROGRESS_NO_SWEEP_INDEX: u8 = 0xFF;
const PROGRESS_FLAG_ACTIVE: u8 = 0b01;
const PROGRESS_FLAG_FINAL: u8 = 0b10;

/// Maps a MOSI command byte to the `TracerCommand` it should signal into
/// `curve_tracer_task`, if any - the one place that grows when a new
/// Pi-issued tracer command is added, instead of a new copy-pasted match
/// arm in `spi_pio_task`'s `Idle` handling each time.
fn tracer_command_for(cmd: u8) -> Option<TracerCommand> {
    match cmd {
        CMD_START_SWEEP => Some(TracerCommand::StartSweep),
        CMD_RELEASE_RELAY => Some(TracerCommand::ReleaseRelay),
        CMD_DEMO_SWEEP_DIM => Some(TracerCommand::DemoSweep(0)),
        CMD_DEMO_SWEEP_BRIGHT => Some(TracerCommand::DemoSweep(1)),
        _ => None,
    }
}
/// First byte of a bulk-read response - lets the Pi tell a genuine
/// bulk-dump frame apart from a torn/mis-synced read before trusting
/// anything else in it.
const BULK_MAGIC: u8 = 0xC5;
/// `[ MAGIC | N_POINTS | (V,I) x TRACER_SWEEP_POINTS | CHECKSUM ]`.
const BULK_FRAME_LEN: usize = 2 + TRACER_SWEEP_POINTS * 4 + 1;
/// Larger of the two frame shapes - `rx`/`tx_buf` are sized to this so
/// `spi_pio_task` can switch between them without a second buffer.
const MAX_FRAME_LEN: usize = if BULK_FRAME_LEN > FRAME_LEN {
    BULK_FRAME_LEN
} else {
    FRAME_LEN
};

/// Returns the configured state machine plus the PIO instruction-memory
/// address its program was loaded at (`resync()` needs this to jump back
/// to the top of the program - see its doc comment for why a hardcoded
/// address would be fragile).
pub fn init(
    pio: Peri<'static, PIO0>,
    pin_sck: Peri<'static, PIN_10>,
    pin_miso: Peri<'static, PIN_11>,
    pin_mosi: Peri<'static, PIN_12>,
    pin_cs: Peri<'static, PIN_13>,
) -> (StateMachine<'static, PIO0, 0>, u8) {
    let Pio {
        mut common,
        mut sm0,
        ..
    } = Pio::new(pio, PioIrqs);

    let sck = common.make_pio_pin(pin_sck);
    let miso = common.make_pio_pin(pin_miso);
    let mosi = common.make_pio_pin(pin_mosi);
    let cs = common.make_pio_pin(pin_cs);

    // PIO program: SPI slave mode 0, 8-bit MSB-first.
    // - preamble: wait for CS to deassert then re-assert (resyncs byte
    //   alignment on a clean frame boundary); the CPU-side resync() is a
    //   fallback for the rare case a frame is aborted mid-transfer, not
    //   the primary mechanism (see the module doc comment)
    // - per bit: drive MISO before SCK rising, sample MOSI on SCK rising
    // - exit bit loop when CS goes high (jmp pin = CS via set_jmp_pin)
    let prg = pio_asm!(
        ".wrap_target",
        "    wait 1 gpio 13", // CS idle (deasserted)
        "    wait 0 gpio 13", // CS asserted -> start of transaction
        "bit_loop:",
        "    out pins, 1",    // setup MISO bit (autopull from TX FIFO)
        "    wait 1 gpio 10", // SCK rising edge
        "    in pins, 1",     // sample MOSI bit (autopush every 8 bits)
        "    jmp pin done",   // CS deasserted? exit (best-effort only)
        "    wait 0 gpio 10", // SCK falling edge — next bit setup
        "    jmp bit_loop",
        "done:",
        ".wrap",
    );

    let loaded = common.load_program(&prg.program);
    let origin = loaded.origin;

    let mut cfg = Config::default();
    cfg.use_program(&loaded, &[]);

    cfg.set_out_pins(&[&miso]);
    cfg.set_in_pins(&[&mosi]);
    cfg.set_jmp_pin(&cs);

    // 8-bit MSB-first via shift-left + threshold 8.
    // TX: byte must sit in the top 8 bits of each u32 word.
    // RX: autopushed u32 has the received byte in bits 7-0.
    cfg.shift_out.direction = ShiftDirection::Left;
    cfg.shift_out.threshold = 8;
    cfg.shift_out.auto_fill = true;

    cfg.shift_in.direction = ShiftDirection::Left;
    cfg.shift_in.threshold = 8;
    cfg.shift_in.auto_fill = true;

    sm0.set_pin_dirs(Direction::Out, &[&miso]);
    sm0.set_pin_dirs(Direction::In, &[&sck, &mosi, &cs]);

    sm0.set_config(&cfg);
    sm0.set_enable(true);

    (sm0, origin)
}

/// Sentinel for "no valid temperature reading" (no working probe on the
/// MAX31865, or no reading yet). An implausible real
/// centi-Celsius reading, so it's unambiguous on the Python side rather
/// than a real (if extreme) value. `MEAS_T_CC` starts at this value, so
/// the frame reports "no reading" until the MAX31865 produces one.
pub(crate) const TEMP_NOT_AVAILABLE_CC: i16 = i16::MIN;

/// XOR checksum over the given data bytes - catches single/few-bit
/// corruption cheaply on both a `no_std` target and in plain Python.
/// Used only by the bulk-read frame, which opens with `BULK_MAGIC` and
/// carries its own point count: misalignment is already caught there, so
/// the checksum only has to catch bit errors. The 12-byte frames have no
/// such marker and use `crc8` instead - see its doc comment.
fn xor_checksum(bytes: &[u8]) -> u8 {
    bytes.iter().fold(0, |acc, b| acc ^ b)
}

/// CRC-8 (polynomial 0x07, init 0xFF) over the 12-byte frames, in both
/// directions - must match `spi_mcu.py`/`spi_test.py` exactly.
///
/// An XOR is position-blind, and that is not an academic weakness here: a
/// MOSI frame at duty 0 is all zeros but the command byte, so a
/// byte-shifted copy of it XORs to the same value and is *accepted*. On
/// the bench a 2-byte-shifted `CMD_START_SWEEP` frame passed validation
/// and applied 69% duty to the SEPIC gate when the Pi had commanded 0.
/// Seeding the XOR does not help (the seed appears on both sides of the
/// comparison and cancels); a CRC's feedback makes it order-dependent, so
/// every shift of every frame this protocol sends is rejected.
///
/// What had been masking this: the Pi polls slower than `FRAME_TIMEOUT`,
/// so the timeout fires between frames and `resync()` realigns the state
/// machine. That is a side effect, not a guarantee - it disappears the
/// moment anything polls faster.
fn crc8(bytes: &[u8]) -> u8 {
    let mut crc: u8 = 0xFF;
    for byte in bytes {
        crc ^= byte;
        for _ in 0..8 {
            crc = if crc & 0x80 != 0 {
                (crc << 1) ^ 0x07
            } else {
                crc << 1
            };
        }
    }
    crc
}

/// MISO checksum: `crc8` over the 8 payload bytes followed by `ack`.
/// `ack` is folded in as a covered byte rather than XORed onto the
/// result, so its position counts too.
/// Covers `settled` as well: the Pi takes a frame with it set as the one
/// measurement for the new duty, so a flipped bit must not pass.
fn miso_checksum(bytes: &[u8; 8], ack: u8, settled: u8) -> u8 {
    let mut covered = [0u8; 10];
    covered[..8].copy_from_slice(bytes);
    covered[8] = ack;
    covered[9] = settled;
    crc8(&covered)
}

/// Build a TX frame (u32 words, byte in top 8 bits for shift_out = Left).
///
/// MISO layout: [ V_H | V_L | I_H | I_L | VOUT_H | VOUT_L | TEMP_H
///   | TEMP_L | CHECKSUM | ACK | STATUS | I_REST ]  (12 bytes total). `I_REST` is
/// the current below 1 mA (see `safety_checks::current_fields`); it has its own
/// parity bit, so old software can keep ignoring the byte. `CHECKSUM` is
/// `crc8` over the 8 telemetry bytes, `ack` and the settled byte - must match
/// `spi_mcu.py`/`spi_test.py` exactly. `ack` is the curve-tracer bulk-read
/// handshake byte: `0x00` in normal operation, `0x80 | point_count` on the
/// one frame that acks a bulk-dump request - see `spi_pio_task`'s doc
/// comment.
///
/// `ack` is covered by the checksum because it is a *command* to the Pi,
/// not a reading: a bit flip setting its top bit makes the Pi issue a
/// `BULK_FRAME_LEN`-byte bulk-read transaction against firmware that is
/// still sending 12-byte telemetry, desyncing the wire. Found on-target -
/// spurious bulk reads with garbage magic bytes, concentrated at sweep start when
/// the linear current sink switches on and the link is noisiest. It sits
/// after `CHECKSUM` in the frame but that is only byte order; both sides
/// fold it in at the same point.
fn build_tx_frame(
    v: u16,
    i_cma: u32,
    vout: u16,
    temp_cc: i16,
    ack: u8,
    status: u8,
) -> [u32; FRAME_LEN] {
    let (i, i_rest) = current_fields(i_cma);
    let data = [
        v.to_be_bytes(),
        i.to_be_bytes(),
        vout.to_be_bytes(),
        (temp_cc as u16).to_be_bytes(),
    ];
    let bytes: [u8; 8] = core::array::from_fn(|idx| data[idx / 2][idx % 2]);
    let settled = if crate::DUTY_SETTLED.load(Ordering::Relaxed) {
        STATUS_SETTLED
    } else {
        0
    };
    let status_byte = settled | STATUS_CONFIG_ACK | state_bits() | status;
    let checksum = miso_checksum(&bytes, ack, status_byte);

    let mut words = [0u32; FRAME_LEN];
    let all = bytes
        .iter()
        .chain(core::iter::once(&checksum))
        .chain(core::iter::once(&ack))
        .chain(core::iter::once(&status_byte))
        .chain(core::iter::once(&i_rest));
    for (word, byte) in words.iter_mut().zip(all) {
        *word = (*byte as u32) << 24;
    }
    words
}

/// Build a bulk-read TX frame: `[ MAGIC | N_POINTS | (V_H|V_L|I_H|I_L) x
/// TRACER_SWEEP_POINTS | CHECKSUM ]`. `CHECKSUM` is the XOR of every
/// preceding byte (magic, count, and all point bytes) - reuses
/// `xor_checksum` like the steady frame, just over a different byte range.
/// `sweep.points` beyond `sweep.count` are the zeroed unfilled tail from an
/// aborted sweep (`mode_curve_tracer::SweepResult`) - sent as-is; the Pi
/// only trusts the first `sweep.count` points.
fn build_bulk_tx_frame(sweep: &SweepResult) -> [u32; BULK_FRAME_LEN] {
    let mut bytes = [0u8; BULK_FRAME_LEN - 1];
    bytes[0] = BULK_MAGIC;
    bytes[1] = sweep.count as u8;
    for (idx, (v, i)) in sweep.points.iter().enumerate() {
        let base = 2 + idx * 4;
        bytes[base..base + 2].copy_from_slice(&v.to_be_bytes());
        bytes[base + 2..base + 4].copy_from_slice(&i.to_be_bytes());
    }
    let checksum = xor_checksum(&bytes);

    let mut words = [0u32; BULK_FRAME_LEN];
    let all = bytes.iter().chain(core::iter::once(&checksum));
    for (word, byte) in words.iter_mut().zip(all) {
        *word = (*byte as u32) << 24;
    }
    words
}

/// Build a progress TX frame: `[ IDX | V_H | V_L | I_H | I_L | FLAGS | 0
/// | 0 | CHECKSUM | ACK | 0 x 2 ]` - same `FRAME_LEN` (12 bytes) and
/// checksum/ack layout as `build_tx_frame`, just a different payload
/// meaning for this one exchange. `ack` is always 0 here: a progress
/// reply never also acks a bulk-dump request (they're different `Idle`
/// transitions).
fn build_progress_tx_frame(progress: &SweepProgress) -> [u32; FRAME_LEN] {
    let mut flags = 0u8;
    if progress.active {
        flags |= PROGRESS_FLAG_ACTIVE;
    }
    if progress.final_point {
        flags |= PROGRESS_FLAG_FINAL;
    }
    let v = progress.v_mv.to_be_bytes();
    let i = progress.i_ma.to_be_bytes();
    let bytes = [progress.index, v[0], v[1], i[0], i[1], flags, 0, 0];
    let ack = 0u8;
    let checksum = miso_checksum(&bytes, ack, 0);

    let mut words = [0u32; FRAME_LEN];
    let all = bytes
        .iter()
        .chain(core::iter::once(&checksum))
        .chain(core::iter::once(&ack));
    for (word, byte) in words.iter_mut().zip(all) {
        *word = (*byte as u32) << 24;
    }
    words
}

/// Build a dimmer status TX frame: `[ 0xD2 | FLAGS | SET_H | SET_L | APPLIED_H
/// | APPLIED_L | AGE | BUDGET_S | CHECKSUM | ACK | 0 x 2 ]`. Same checksum and ack
/// layout as `build_progress_tx_frame`.
fn build_dimmer_tx_frame(reply: &StatusReply) -> [u32; FRAME_LEN] {
    let set = reply.set.to_be_bytes();
    let applied = reply.applied.to_be_bytes();
    let bytes = [
        DIMMER_MAGIC,
        reply.flags,
        set[0],
        set[1],
        applied[0],
        applied[1],
        reply.age,
        reply.budget_s,
    ];
    let ack = 0u8;
    let checksum = miso_checksum(&bytes, ack, 0);

    let mut words = [0u32; FRAME_LEN];
    let all = bytes
        .iter()
        .chain(core::iter::once(&checksum))
        .chain(core::iter::once(&ack));
    for (word, byte) in words.iter_mut().zip(all) {
        *word = (*byte as u32) << 24;
    }
    words
}

/// Build a tracker status TX frame: `[ 0xE2 | SEQ | D_H | D_L | V_H | V_L |
/// I_H | I_L | CHECKSUM | FLAGS | 0 x 2 ]`. `FLAGS` sits in the ack byte, which
/// the checksum covers; bit 7 stays clear there.
fn build_tracker_tx_frame(reply: &TrackerReply) -> [u32; FRAME_LEN] {
    let duty = reply.duty.to_be_bytes();
    let v = reply.v_mv.to_be_bytes();
    let i = reply.i_ma.to_be_bytes();
    let bytes = [
        TRACKER_MAGIC,
        reply.seq,
        duty[0],
        duty[1],
        v[0],
        v[1],
        i[0],
        i[1],
    ];
    let checksum = miso_checksum(&bytes, reply.flags, 0);

    let mut words = [0u32; FRAME_LEN];
    let all = bytes
        .iter()
        .chain(core::iter::once(&checksum))
        .chain(core::iter::once(&reply.flags));
    for (word, byte) in words.iter_mut().zip(all) {
        *word = (*byte as u32) << 24;
    }
    words
}

/// How long the first PowerSupply request stays armed, waiting for the
/// confirming second one.
const PSU_ARM_WINDOW: Duration = Duration::from_millis(1000);

/// Time budget for one 12-byte frame's RX side. At the Pi's control period
/// (1 kHz nominal) a normal frame completes in microseconds even at a
/// conservative SPI clock; 100 ms is generous headroom that only trips on a
/// genuinely stalled/aborted transfer, not jitter.
const FRAME_TIMEOUT: Duration = Duration::from_millis(100);

/// Time budget for the one `BULK_FRAME_LEN`-byte bulk-read exchange
/// specifically - `FRAME_TIMEOUT` alone was calibrated for `FRAME_LEN` (12)
/// and reused unchanged here on the assumption raw SPI clock time is what
/// matters (only a few ms more at 200 kHz), but the RX side isn't
/// DMA-driven - it's `BULK_FRAME_LEN` individual IRQ-driven `wait_pull()`
/// word-waits instead of `FRAME_LEN`'s 12, and each one carries real executor
/// wake/reschedule overhead on top of the raw clock time. Found on-target:
/// the bulk-read consistently timed out under `FRAME_TIMEOUT` while every
/// other (steady-frame) exchange, including other curve-tracer commands,
/// worked reliably - a size-proportional overhead, not a general link
/// problem, matches that symptom.
const BULK_FRAME_TIMEOUT: Duration = Duration::from_millis(500);

/// Extra time for a frame that is on the wire when the timeout expires. A
/// resync then would tear it: with an idle host this happens whenever its
/// poll period is close to a multiple of `FRAME_TIMEOUT`.
const IN_FLIGHT_GRACE: Duration = Duration::from_millis(5);

/// CS (GPIO13, active low) is asserted.
fn cs_asserted() -> bool {
    embassy_rp::pac::SIO.gpio_in(0).read() & (1 << 13) == 0
}

/// Consecutive frame timeouts (~100 ms each for a steady frame,
/// `BULK_FRAME_TIMEOUT` if one happens to be the rare bulk-read exchange)
/// after which the SPI master is considered gone, not just briefly
/// glitching: `spi_pio_task` forces `DUTY` to 0 so the gate stops
/// switching instead of free-running the last commanded duty with no
/// host watching. Resets on the next valid frame.
const LINK_LOST_TIMEOUTS: u32 = 5; // ~500 ms of total silence

/// How long MOSI frames can keep failing their CRC before DUTY is forced to
/// 0. Such frames still complete, so they reset `consecutive_timeouts` and
/// the silence-based link-lost check never fires. Without this, a link that
/// only sends corrupt frames holds the gate at its last duty forever. Same
/// ~500 ms as `LINK_LOST_TIMEOUTS`.
const MOSI_INVALID_LINK_LOST: Duration = Duration::from_millis(500);

/// MOSI frame health, kept across exchanges by `spi_pio_task`.
struct MosiHealth {
    checksum_failures: u32,
    last_valid: Instant,
    duty_forced_off: bool,
}

impl MosiHealth {
    fn new() -> Self {
        Self {
            checksum_failures: 0,
            last_valid: Instant::now(),
            duty_forced_off: false,
        }
    }
}

/// Force the state machine back to a known-clean state: halted, FIFOs
/// flushed, program counter at instruction `origin` (the top of
/// `.wrap_target`, i.e. the `wait 1 gpio 13` CS-idle check), then resumed.
///
/// Called only from the timeout-recovery path in `spi_pio_task` - see its
/// doc comment for why this must NOT run after every successful frame.
///
/// Jumps to `origin` (the program's actual load address in the PIO's
/// shared instruction memory, captured once at `init()` time via
/// `exec_jmp` - embassy-rp's own helper for this, instead of a hand-rolled
/// raw instruction word). `restart()` additionally clears the ISR/OSR and
/// shift counters (`clear_fifos()` covers the FIFO contents; `restart()`
/// does not touch the program counter, which is why the explicit jump
/// above is still required).
fn resync(sm: &mut StateMachine<'static, PIO0, 0>, origin: u8) {
    sm.set_enable(false);
    sm.clear_fifos();
    unsafe {
        sm.exec_jmp(origin);
    }
    sm.restart();
    sm.set_enable(true);
}

/// Curve-tracer bulk-read handshake - drives which frame shape
/// `spi_pio_task`'s next exchange uses. All three states use `FRAME_LEN`
/// except `DoBulk`, the one exchange that uses `BULK_FRAME_LEN`:
///
/// 1. `Idle`: steady `FRAME_LEN` telemetry frames. If the Pi's MOSI spare
///    byte carries `CMD_REQUEST_BULK_DUMP` and a sweep result is available
///    (`mode_curve_tracer::take_last_sweep()`), advance to `SendAck`.
/// 2. `SendAck(sweep)`: still a `FRAME_LEN` exchange - its TX carries the
///    ack (`0x80 | point_count`) in the frame's first spare MISO byte.
///    Once the Pi reads that ack (from this exchange's RX, on its side),
///    it issues the bulk-sized transaction next - so regardless of this
///    exchange's own RX content, always advance to `DoBulk`.
/// 3. `DoBulk(sweep)`: this exchange itself is the `BULK_FRAME_LEN`
///    transaction (`build_bulk_tx_frame`); its RX is dummy bytes, not
///    parsed. Always returns to `Idle` afterward - a sweep result is
///    fetched at most once.
///
/// A frame timeout at any point (Pi didn't follow through, or a torn
/// frame) resets straight to `Idle` rather than trying to resume mid
/// handshake - see the timeout branch in `spi_pio_task`.
///
/// `SendProgress(SweepProgress)`: a one-exchange reply to
/// `CMD_STREAM_POLL`, entered from `Idle` the same way `SendAck` is -
/// the snapshot is captured (via `mode_curve_tracer::peek_progress`)
/// while still in `Idle`, then carried into this state so the frame-shape
/// decision and the data sent are read from the same value in the same
/// iteration. Unlike the bulk-read handshake this is only ever one
/// `FRAME_LEN` exchange (progress fits in the steady frame's spare
/// bytes), so it always returns straight to `Idle` afterward.
enum BulkState {
    Idle,
    SendAck(SweepResult),
    DoBulk(SweepResult),
    SendProgress(SweepProgress),
    SendDimmer(StatusReply),
    SendTracker(TrackerReply),
}

/// A host frame has a valid CRC and zeros in bytes 4-11. A frame that slipped by
/// a few bits can pass the CRC, but then the padding is rarely still zero.
fn host_frame_ok(rx: &[u32]) -> bool {
    crc8(&[rx[0] as u8, rx[1] as u8, rx[3] as u8]) == rx[2] as u8
        && rx[4..12].iter().all(|&w| w as u8 == 0)
}

/// Applies one `FRAME_LEN` exchange's RX as a normal duty-update frame -
/// shared by the `Idle` and `SendAck` cases (both are steady-shaped
/// frames from the Pi's own duty-control perspective; only `DoBulk`'s RX
/// is dummy/unparsed). See `spi_pio_task`'s doc comment for the checksum
/// contract. Returns the validated `cmd` byte (`rx[3]`) if the checksum
/// passed, `None` otherwise - `cmd` participates in `CHECKSUM`
/// (`crc8(&[duty_h, duty_l, cmd])`) precisely so a corrupted frame can't
/// spoof `CMD_REQUEST_BULK_DUMP` by chance: a bit flip landing on `cmd`
/// alone now also mismatches the checksum, same as a flip on `duty_h`/`duty_l`
/// already did.
fn apply_duty_frame(
    rx: &[u32],
    last_logged_duty: &mut Option<u16>,
    health: &mut MosiHealth,
) -> Option<u8> {
    // RX autopush puts byte in bits 7-0 (shift_in = Left).
    let duty_h = rx[0] as u8;
    let duty_l = rx[1] as u8;
    let cmd = rx[3] as u8;

    if host_frame_ok(rx) {
        let duty = ((duty_h as u16) << 8) | duty_l as u16;
        PACKET_COUNT.fetch_add(1, Ordering::Relaxed);
        health.last_valid = Instant::now();
        health.duty_forced_off = false;
        dimmer::set_link_lost(false);

        if cmd == 0 || cmd == CMD_SET_DUTY {
            // A duty from the host takes the gate back from the tracker.
            mode_tracker::stop(TrackerStop::Host);
            let old_duty = DUTY.swap(duty, Ordering::Relaxed);

            if duty != old_duty || cmd == CMD_SET_DUTY {
                crate::request_measurement();
            }

            // Log only on change - at the Pi's control period this would
            // otherwise flood RTT every frame; V/I are already logged
            // periodically by sensors_task.
            if *last_logged_duty != Some(duty) {
                defmt::info!("rx: duty={}%", duty as u32 * 100 / 65535);
                *last_logged_duty = Some(duty);
            }
        }
        Some(cmd)
    } else {
        // Corrupted-but-complete frame: keep the last-good DUTY rather
        // than apply garbage, and don't act on `cmd` either -
        // a corrupted frame's command byte is not trustworthy. Rate
        // limited - a jammed link could otherwise flood RTT every frame.
        //
        // It may have been a new duty, so the held measurement is no
        // longer known to match what the Pi asked for. Clearing the flag
        // makes the Pi's poll wait and send the duty again, instead of
        // taking the old measurement as the new one.
        crate::DUTY_SETTLED.store(false, Ordering::Relaxed);
        health.checksum_failures += 1;
        if health.checksum_failures == 1 || health.checksum_failures.is_multiple_of(100) {
            defmt::warn!(
                "spi_pio_task: MOSI checksum mismatch, keeping last duty ({} total)",
                health.checksum_failures
            );
        }
        if Instant::now() - health.last_valid >= MOSI_INVALID_LINK_LOST {
            DUTY.store(0, Ordering::Relaxed);
            mode_tracker::stop(TrackerStop::LinkLost);
            if !health.duty_forced_off {
                defmt::error!("spi_pio_task: no valid MOSI frame for 500 ms, forcing duty to 0");
                health.duty_forced_off = true;
            }
            dimmer::set_link_lost(true);
        }
        None
    }
}

/// Builds the TX buffer for `state`'s exchange - always reads live
/// `MEAS_*` atomics (builds the next telemetry frame fresh each time,
/// same as before the bulk-read handshake existed), padded to
/// `MAX_FRAME_LEN`; only the first `FRAME_LEN`/`BULK_FRAME_LEN` words are
/// ever pushed to DMA (the caller slices by the same `state` match).
fn build_tx_buf_for_state(state: &BulkState, config_ack: u8) -> [u32; MAX_FRAME_LEN] {
    let mut buf = [0u32; MAX_FRAME_LEN];
    match state {
        BulkState::DoBulk(sweep) => {
            buf[..BULK_FRAME_LEN].copy_from_slice(&build_bulk_tx_frame(sweep));
        }
        BulkState::SendProgress(progress) => {
            buf[..FRAME_LEN].copy_from_slice(&build_progress_tx_frame(progress));
        }
        BulkState::SendDimmer(reply) => {
            buf[..FRAME_LEN].copy_from_slice(&build_dimmer_tx_frame(reply));
        }
        BulkState::SendTracker(reply) => {
            buf[..FRAME_LEN].copy_from_slice(&build_tracker_tx_frame(reply));
        }
        BulkState::SendAck(sweep) => {
            let v = MEAS_V_MV.load(Ordering::Relaxed);
            let i = MEAS_I_CMA.load(Ordering::Relaxed);
            let vout = MEAS_ADC_VOUT_MV.load(Ordering::Relaxed);
            let temp = MEAS_T_CC.load(Ordering::Relaxed);
            let ack = 0x80 | (sweep.count as u8);
            let status = if sweep.aborted {
                STATUS_SWEEP_ABORTED
            } else {
                0
            };
            buf[..FRAME_LEN].copy_from_slice(&build_tx_frame(v, i, vout, temp, ack, status));
        }
        BulkState::Idle => {
            let v = MEAS_V_MV.load(Ordering::Relaxed);
            let i = MEAS_I_CMA.load(Ordering::Relaxed);
            let vout = MEAS_ADC_VOUT_MV.load(Ordering::Relaxed);
            let temp = MEAS_T_CC.load(Ordering::Relaxed);
            buf[..FRAME_LEN].copy_from_slice(&build_tx_frame(v, i, vout, temp, config_ack, 0));
        }
    }
    buf
}

/// SPI exchange task — full-duplex DMA TX + async RX via `join`.
///
/// DMA feeds the PIO TX FIFO in hardware (DREQ-paced, ns latency), so the
/// 4-deep FIFO never underruns even at 8 MHz with a 12-byte frame.
///
/// `join` runs TX DMA and RX `wait_pull` concurrently using `sm.rx_tx()`
/// split borrows so both halves can be borrowed simultaneously. The whole
/// exchange is wrapped in a timeout so a short/aborted frame (fewer than 96
/// SCK edges) cannot leave the DMA transfer and the RX pull stuck forever;
/// on timeout the frame is dropped (a single torn read must not overwrite
/// `DUTY` with garbage) and the state machine is forced back to a clean
/// starting point via `resync()`. After `LINK_LOST_TIMEOUTS` consecutive
/// timeouts the master is considered gone, not just glitching, and `DUTY`
/// is forced to 0 - see that const's doc comment.
///
/// `resync()` runs ONLY on that (rare, exceptional) timeout path, not after
/// every successful frame. An earlier version of this fix called it every
/// frame on the theory that the PIO program's own CS-edge resync is
/// unreachable in steady state - on-target testing showed that routinely
/// disabling/flushing/restarting the state machine every frame corrupts
/// its IRQ-driven RX wakeup (`wait_pull()` never resolves again after a
/// couple of frames, with no timeout firing either - consistent with the
/// PIO's interrupt latch ending up in a state embassy's driver never sees
/// a fresh edge on). Confining `resync()` to genuine failures keeps the
/// steady-state path untouched and only exercises the recovery code when
/// there is actually something to recover from.
///
/// MOSI (RPi→Pico): [ DUTY_H | DUTY_L | CHECKSUM | CMD | 0 x 8 ]
/// MISO (Pico→RPi): [ V_H | V_L | I_H | I_L | VOUT_H | VOUT_L | TEMP_H
///   | TEMP_L | CHECKSUM | ACK | STATUS | I_REST ]
///
/// After a config command, the next exchange's `ACK` says if it was
/// applied or refused (`CONFIG_ACK`). No ack means the command was lost.
///
/// `CHECKSUM` is `crc8` over the data bytes in each direction - it does
/// not grow the frame, both directions still 12 bytes. A MOSI checksum mismatch is treated like a
/// torn frame: `DUTY` is left at its last-good value (never zeroed by a
/// single mismatch) and does NOT count toward `consecutive_timeouts` -
/// the master is clearly still talking, just corrupted, a different
/// failure mode than sustained silence.
///
/// `CMD`/`ACK` are the curve-tracer bulk-read handshake bytes - see
/// `BulkState`'s doc comment for the full three-step protocol. They
/// ride in the steady frame's spare bytes. Both participate in their
/// direction's `CHECKSUM` - `crc8(&[duty_h, duty_l, cmd])` for MOSI (see
/// `apply_duty_frame`), `crc8` over the telemetry bytes plus `ack` for
/// MISO (see `build_tx_frame`) - since each is a command to the other
/// side rather than a reading. The handshake's own third step is a **separate**, larger
/// (`BULK_FRAME_LEN`-byte) transaction, not part of this steady frame at
/// all - `this_frame_len` below switches to it only for that one exchange.
#[embassy_executor::task]
pub async fn spi_pio_task(
    mut sm: StateMachine<'static, PIO0, 0>,
    origin: u8,
    mut dma: dma::Channel<'static>,
) {
    defmt::info!(
        "spi_pio_task: PIO SPI slave running (DMA TX, {} byte frame, {} byte bulk-read frame)",
        FRAME_LEN,
        BULK_FRAME_LEN
    );

    let mut bulk_state = BulkState::Idle;
    // Answer to the last config frame, sent in the next exchange only.
    let mut config_ack: u8 = 0;
    let mut tx_buf = build_tx_buf_for_state(&bulk_state, config_ack);
    let mut consecutive_timeouts: u32 = 0;
    let mut last_logged_duty: Option<u16> = None;
    let mut mosi_health = MosiHealth::new();
    // When the first of the two CMD_SET_CONFIG_PSU frames that enter
    // PowerSupply mode arrived, and with which loop mode.
    let mut psu_armed: Option<(u8, Instant)> = None;

    loop {
        if matches!(bulk_state, BulkState::Idle) {
            tx_buf = build_tx_buf_for_state(&bulk_state, config_ack);
        }

        let (this_frame_len, frame_timeout) = match &bulk_state {
            BulkState::DoBulk(_) => (BULK_FRAME_LEN, BULK_FRAME_TIMEOUT),
            BulkState::Idle
            | BulkState::SendAck(_)
            | BulkState::SendProgress(_)
            | BulkState::SendDimmer(_)
            | BulkState::SendTracker(_) => (FRAME_LEN, FRAME_TIMEOUT),
        };

        let mut rx = [0u32; MAX_FRAME_LEN];

        // TX (DMA) and RX (wait_pull) run concurrently via split borrows.
        // The block drops the future, and its borrow of `sm`, before any
        // resync.
        let timed_out = {
            let (rx_half, tx_half) = sm.rx_tx();
            let mut exchange = pin!(join(
                tx_half.dma_push(&mut dma, &tx_buf[..this_frame_len], false),
                async {
                    for slot in &mut rx[..this_frame_len] {
                        *slot = rx_half.wait_pull().await;
                    }
                },
            ));
            let mut done = with_timeout(frame_timeout, exchange.as_mut()).await.is_ok();
            if !done && cs_asserted() {
                done = with_timeout(IN_FLIGHT_GRACE, exchange.as_mut())
                    .await
                    .is_ok();
            }
            !done
        };

        if timed_out {
            // No Pi attached is expected/normal in PowerSupply mode
            // (mode_power_supply.rs) - suppress the WARN spam there.
            let log_link_state = FirmwareMode::from_u8(FIRMWARE_MODE.load(Ordering::Relaxed))
                != FirmwareMode::PowerSupply;

            // Dropping `exchange` here cancels the DMA push (its Drop impl
            // aborts the channel) and the pending `wait_pull`s.
            // Re-arm TX with the last-known-good V/I for the next attempt;
            // DUTY is left untouched by a single torn frame (see doc
            // comment above) but forced to 0 if the master appears gone.
            consecutive_timeouts += 1;
            // A stale ack must not answer the host's retry.
            config_ack = 0;
            // A torn frame may have been a new duty: same reason as the
            // checksum-failure path in apply_duty_frame.
            crate::DUTY_SETTLED.store(false, Ordering::Relaxed);
            // Rate-limited like MOSI checksum failures - a sustained
            // outage would otherwise flood RTT every 100 ms.
            if log_link_state
                && (consecutive_timeouts == 1 || consecutive_timeouts.is_multiple_of(100))
            {
                defmt::warn!(
                    "spi_pio_task: frame timeout waiting for a {}-byte exchange, resyncing \
                     (duty unchanged) ({} consecutive)",
                    this_frame_len,
                    consecutive_timeouts
                );
            }
            resync(&mut sm, origin);
            if consecutive_timeouts == LINK_LOST_TIMEOUTS && log_link_state {
                defmt::error!("spi_pio_task: link lost, forcing duty to 0");
            }
            if consecutive_timeouts >= LINK_LOST_TIMEOUTS {
                DUTY.store(0, Ordering::Relaxed);
                mode_tracker::stop(TrackerStop::LinkLost);
                dimmer::set_link_lost(true);
            }
            // A torn/aborted frame mid bulk-read handshake must not leave
            // this task expecting a frame shape the Pi has moved on from -
            // always fall back to Idle, same reasoning as DUTY being safe
            // to leave unresolved on a single miss (see BulkState's doc
            // comment). The held sweep goes back to LAST_SWEEP rather than
            // being dropped with the state: `take_last_sweep()` already
            // removed it, so discarding it here destroys the only copy and
            // the Pi's retry finds nothing. Found on-target: a Pi polling
            // slower than FRAME_TIMEOUT made the firmware time out between
            // every poll, so the handshake was reset - and the result
            // thrown away - on every single attempt.
            match core::mem::replace(&mut bulk_state, BulkState::Idle) {
                BulkState::SendAck(sweep) | BulkState::DoBulk(sweep) => {
                    mode_curve_tracer::restore_last_sweep(sweep);
                }
                // Nothing to restore: `peek_progress()` doesn't consume,
                // so a dropped `SendProgress` frame just means the next
                // poll re-reads the same (still-current) snapshot.
                BulkState::Idle
                | BulkState::SendProgress(_)
                | BulkState::SendDimmer(_)
                | BulkState::SendTracker(_) => {}
            }
            tx_buf = build_tx_buf_for_state(&bulk_state, config_ack);
            continue;
        }
        consecutive_timeouts = 0;

        // A bad checksum can mean the byte framing has slipped, and a slip
        // does not heal while the host keeps sending. The PIO program waits
        // for CS idle after a resync, so the next frame starts aligned. A
        // bulk frame carries no checksum from the host.
        if !matches!(bulk_state, BulkState::DoBulk(_)) && !host_frame_ok(&rx) {
            resync(&mut sm, origin);
        }

        bulk_state = match bulk_state {
            BulkState::DoBulk(_) => {
                defmt::info!("spi_pio_task: bulk-dump transaction complete");
                BulkState::Idle
            }
            BulkState::SendAck(sweep) => {
                apply_duty_frame(&rx, &mut last_logged_duty, &mut mosi_health);
                BulkState::DoBulk(sweep)
            }
            BulkState::SendDimmer(_) | BulkState::SendTracker(_) => {
                apply_duty_frame(&rx, &mut last_logged_duty, &mut mosi_health);
                BulkState::Idle
            }
            BulkState::SendProgress(_) => {
                // Same shape as SendAck above: this exchange's RX is a
                // normal duty-update frame, not something to inspect for a
                // second command - one progress reply is one exchange.
                apply_duty_frame(&rx, &mut last_logged_duty, &mut mosi_health);
                BulkState::Idle
            }
            BulkState::Idle => {
                let cmd = apply_duty_frame(&rx, &mut last_logged_duty, &mut mosi_health);
                // These are applied below without conditions. The PSU
                // command can be refused, so it sets its own answer.
                config_ack = match cmd {
                    Some(
                        c @ (CMD_SET_CONFIG_JUMPERS
                        | CMD_SET_CONFIG_MAX31865
                        | CMD_SET_CONFIG_CUTOFF_I
                        | CMD_SET_CONFIG_CUTOFF_V
                        | CMD_SET_CONFIG_PSU_TARGET
                        | CMD_SET_CONFIG_FIXED_DUTY
                        | CMD_SET_CONFIG_RON
                        | CMD_RESET_CUTOFF),
                    ) => CONFIG_ACK | (c & 0x0F),
                    _ => 0,
                };
                match cmd {
                    Some(CMD_REQUEST_BULK_DUMP) => match mode_curve_tracer::take_last_sweep() {
                        Some(sweep) => {
                            defmt::info!(
                                "spi_pio_task: bulk-dump request acked, {} points",
                                sweep.count
                            );
                            BulkState::SendAck(sweep)
                        }
                        None => BulkState::Idle,
                    },
                    Some(CMD_STREAM_POLL) => {
                        let progress =
                            mode_curve_tracer::peek_progress().unwrap_or(SweepProgress {
                                index: PROGRESS_NO_SWEEP_INDEX,
                                v_mv: 0,
                                i_ma: 0,
                                active: false,
                                final_point: false,
                            });
                        BulkState::SendProgress(progress)
                    }
                    Some(CMD_DIMMER_SET) => {
                        let val = ((rx[0] as u16) << 8) | (rx[1] as u16);
                        dimmer::host_set_alpha(val);
                        BulkState::Idle
                    }
                    Some(CMD_DIMMER_STATUS) => BulkState::SendDimmer(dimmer::status_reply()),
                    Some(CMD_TRACKER_STATUS) => BulkState::SendTracker(mode_tracker::reply()),
                    Some(CMD_START_TRACKER) => {
                        let permille = ((rx[0] as u16) << 8) | (rx[1] as u16);
                        config_ack = CONFIG_ACK | (CMD_START_TRACKER & 0x0F);
                        if !mode_tracker::start(permille) {
                            config_ack |= CONFIG_ACK_REFUSED;
                        }
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_JUMPERS) => {
                        let duty_h = rx[0] as u8;
                        let duty_l = rx[1] as u8;
                        crate::ADC_VIN_DIVIDER_RANGE.store(duty_h, Ordering::Relaxed);
                        crate::ADC_VOUT_DIVIDER_RANGE.store(duty_l, Ordering::Relaxed);
                        defmt::info!("config: Vin jumper={}, Vout jumper={}", duty_h, duty_l);
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_MAX31865) => {
                        let duty_l = rx[1] as u8;
                        let enabled = duty_l != 0;
                        crate::MAX31865_ENABLED.store(enabled, Ordering::Relaxed);
                        defmt::info!("config: MAX31865 enabled={}", enabled);
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_CUTOFF_I) => {
                        let val = ((rx[0] as u16) << 8) | (rx[1] as u16);
                        let val = crate::clamp_cutoff(val, crate::CUTOFF_I_MAX_CEILING_MA);
                        crate::CUTOFF_IMAX_MA.store(val, Ordering::Relaxed);
                        defmt::info!("config: Cutoff Imax={} mA", val);
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_CUTOFF_V) => {
                        let val = ((rx[0] as u16) << 8) | (rx[1] as u16);
                        let val = crate::clamp_cutoff(val, crate::CUTOFF_V_MAX_CEILING_MV);
                        crate::CUTOFF_VMAX_MV.store(val, Ordering::Relaxed);
                        defmt::info!("config: Cutoff Vmax={} mV", val);
                        BulkState::Idle
                    }
                    Some(CMD_RESET_CUTOFF) => {
                        // Safe to clear on request: the gate loop checks
                        // the live values every tick and trips again at
                        // once if the fault is still there.
                        crate::CUTOFF_TRIPPED.store(false, Ordering::Relaxed);
                        defmt::info!("config: Cutoff reset");
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_PSU) => {
                        let mode = rx[0] as u8;
                        let loop_mode = rx[1] as u8;
                        // PowerSupply mode runs with no Pi watchdog. Do not
                        // enter it while the relay holds the panel on the
                        // bleed path or a cutoff is latched: the board is
                        // not in a known-good state then.
                        let to_psu = FirmwareMode::from_u8(mode) == FirmwareMode::PowerSupply;
                        let unsafe_now = crate::TRACER_ACTIVE.load(Ordering::Relaxed)
                            || crate::RELAY_ENGAGED.load(Ordering::Relaxed)
                            || crate::CUTOFF_TRIPPED.load(Ordering::Relaxed);
                        // Second check: entering PowerSupply needs the same
                        // frame twice within PSU_ARM_WINDOW, so one stray or
                        // corrupted-but-valid frame cannot switch modes.
                        let confirmed = match psu_armed {
                            Some((armed_loop, at)) => {
                                armed_loop == loop_mode && at.elapsed() <= PSU_ARM_WINDOW
                            }
                            None => false,
                        };
                        if to_psu && unsafe_now {
                            psu_armed = None;
                            config_ack =
                                CONFIG_ACK | CONFIG_ACK_REFUSED | (CMD_SET_CONFIG_PSU & 0x0F);
                            defmt::warn!("config: PowerSupply mode refused (tracer or cutoff)");
                        } else if to_psu
                            && FirmwareMode::from_u8(FIRMWARE_MODE.load(Ordering::Relaxed))
                                == FirmwareMode::PowerSupply
                            && crate::mode_power_supply::POWER_SUPPLY_LOOP.load(Ordering::Relaxed)
                                == loop_mode
                        {
                            // A repeat of the running mode changes nothing. It
                            // must be acked, or a host retry after a lost frame
                            // would only arm again.
                            psu_armed = None;
                            config_ack = CONFIG_ACK | (CMD_SET_CONFIG_PSU & 0x0F);
                        } else if to_psu && !confirmed {
                            psu_armed = Some((loop_mode, Instant::now()));
                            defmt::info!("config: PowerSupply mode armed, send again to confirm");
                        } else {
                            psu_armed = None;
                            config_ack = CONFIG_ACK | (CMD_SET_CONFIG_PSU & 0x0F);
                            crate::FIRMWARE_MODE.store(mode, Ordering::Relaxed);
                            crate::mode_power_supply::POWER_SUPPLY_LOOP
                                .store(loop_mode, Ordering::Relaxed);
                            defmt::info!(
                                "config: FirmwareMode={}, PowerSupplyLoop={}",
                                mode,
                                loop_mode
                            );
                        }
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_PSU_TARGET) => {
                        let val = ((rx[0] as u16) << 8) | (rx[1] as u16);
                        let val = val.min(crate::PSU_VOUT_TARGET_CEILING_MV);
                        crate::mode_power_supply::POWER_SUPPLY_VOUT_MV
                            .store(val, Ordering::Relaxed);
                        defmt::info!("config: PSU Vout target={} mV", val);
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_FIXED_DUTY) => {
                        let val = ((rx[0] as u16) << 8) | (rx[1] as u16);
                        let val = val.min(crate::DUTY_MAX);
                        crate::mode_power_supply::POWER_SUPPLY_FIXED_DUTY
                            .store(val, Ordering::Relaxed);
                        defmt::info!("config: PSU fixed duty={}", val);
                        BulkState::Idle
                    }
                    Some(CMD_SET_CONFIG_RON) => {
                        let val = ((rx[0] as u16) << 8) | (rx[1] as u16);
                        crate::RON_MOHM.store(val, Ordering::Relaxed);
                        defmt::info!("config: Ron={} mOhm", val);
                        BulkState::Idle
                    }
                    Some(cmd) => {
                        if let Some(tracer_cmd) = tracer_command_for(cmd) {
                            mode_curve_tracer::TRACER_COMMAND.signal(tracer_cmd);
                        }
                        BulkState::Idle
                    }
                    None => BulkState::Idle,
                }
            }
        };

        tx_buf = build_tx_buf_for_state(&bulk_state, config_ack);
    }
}
