"""Abstract V/I sense + duty-cycle drive interface."""

from abc import ABC, abstractmethod


class SignalSource(ABC):
    """V/I sensing and duty-cycle drive abstraction.

    All MPPT algorithms in this SDK interact with the world exclusively
    through this interface. The main implementations are:

    - ``SimulatedSource`` — wraps a panel model + DC-DC converter + load and
      computes ``(V, I)`` from the requested duty cycle.
    - ``SpiMcuSource`` — talks to the RP2040 board over SPI, which reads V
      and I and drives the SEPIC switch.

    Algorithms must not branch on which one they are talking to.
    """

    @abstractmethod
    def read(self) -> tuple[float, float]:
        """Return the most recent ``(voltage, current)`` measurement."""

    @abstractmethod
    def write(self, duty_cycle: float) -> None:
        """Apply a new duty cycle to the converter."""
