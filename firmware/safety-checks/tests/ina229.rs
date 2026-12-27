//! Runs `pipico_board/src/ina229.rs` on the host against a fake INA229.
//! The modules below stand in for the parts of `embassy-rp` it uses.

extern crate self as embassy_rp;

pub mod peripherals {
    pub struct SPI0;
}

pub mod gpio {
    use core::marker::PhantomData;

    #[derive(Default)]
    pub struct Output<'d>(PhantomData<&'d ()>);

    impl Output<'_> {
        pub fn set_low(&mut self) {}
        pub fn set_high(&mut self) {}
    }
}

pub mod spi {
    use core::marker::PhantomData;

    pub struct Blocking;

    /// Empty, as in `embassy-rp`: a blocking transfer cannot fail.
    #[derive(Debug)]
    pub enum Error {}

    pub struct Spi<'d, T, M> {
        pub chip: super::Chip,
        /// The 20-bit `CURRENT` result, as the chip holds it.
        pub current_counts: i32,
        _p: PhantomData<(&'d (), T, M)>,
    }

    impl<T, M> Spi<'_, T, M> {
        pub fn new(chip: super::Chip) -> Self {
            Self {
                chip,
                current_counts: 0,
                _p: PhantomData,
            }
        }

        pub fn blocking_write(&mut self, data: &[u8]) -> Result<(), Error> {
            if let super::Chip::Powered { shunt_cal } = &mut self.chip
                && data[0] >> 2 == 0x02
            {
                *shunt_cal = u16::from_be_bytes([data[1], data[2]]);
            }
            Ok(())
        }

        pub fn blocking_transfer(&mut self, read: &mut [u8], write: &[u8]) -> Result<(), Error> {
            if let super::Chip::Powered { .. } = self.chip
                && write[0] >> 2 == 0x07
            {
                let raw = self.current_counts << 4;
                read[1..].copy_from_slice(&raw.to_be_bytes()[1..]);
                return Ok(());
            }
            match self.chip {
                super::Chip::Dead { miso } => read.fill(miso),
                super::Chip::Powered { shunt_cal } => {
                    let value: &[u8] = match write[0] >> 2 {
                        0x02 => &shunt_cal.to_be_bytes(),
                        0x3E => b"TI",
                        _ => &[0; 3],
                    };
                    let n = read.len() - 1;
                    read[1..].copy_from_slice(&value[..n]);
                }
            }
            Ok(())
        }
    }
}

/// What is on the other end of the bus.
pub enum Chip {
    Powered {
        shunt_cal: u16,
    },
    /// No answer: every byte reads as `miso`.
    Dead {
        miso: u8,
    },
}

/// `SHUNT_CAL` after a reset (datasheet).
const SHUNT_CAL_RESET: u16 = 0x1000;

#[allow(dead_code)]
#[path = "../../pipico_board/src/ina229.rs"]
mod ina229;

type Bus = spi::Spi<'static, peripherals::SPI0, spi::Blocking>;

fn booted() -> (ina229::Ina229, Bus, gpio::Output<'static>) {
    let mut ina = ina229::Ina229::new();
    let mut bus = Bus::new(Chip::Powered {
        shunt_cal: SHUNT_CAL_RESET,
    });
    let mut cs = gpio::Output::default();
    ina.init(&mut bus, &mut cs).unwrap();
    (ina, bus, cs)
}

#[test]
fn a_healthy_sensor_reads() {
    let (mut ina, mut bus, mut cs) = booted();
    assert_eq!(ina.read_current_cma(&mut bus, &mut cs), Ok(0));
}

#[test]
fn a_dead_sensor_is_an_error_not_zero_amps() {
    for miso in [0x00, 0xFF] {
        let (mut ina, mut bus, mut cs) = booted();
        bus.chip = Chip::Dead { miso };
        assert!(ina.read_current_cma(&mut bus, &mut cs).is_err());
    }
}

#[test]
fn a_reset_sensor_is_an_error_until_init_runs_again() {
    let (mut ina, mut bus, mut cs) = booted();
    bus.chip = Chip::Powered {
        shunt_cal: SHUNT_CAL_RESET,
    };
    assert!(ina.read_current_cma(&mut bus, &mut cs).is_err());
    ina.init(&mut bus, &mut cs).unwrap();
    assert_eq!(ina.read_current_cma(&mut bus, &mut cs), Ok(0));
}

#[test]
fn current_keeps_hundredths_of_a_milliamp() {
    let (mut ina, mut bus, mut cs) = booted();
    // 25 762 counts of 1000 mA / 2^19 are 49.137 mA.
    bus.current_counts = 25_762;
    assert_eq!(ina.read_current_cma(&mut bus, &mut cs), Ok(4913));
    bus.current_counts = -25_762;
    assert_eq!(ina.read_current_cma(&mut bus, &mut cs), Ok(0));
}
