"""Opt-in extension of SAT's existing PWM controller.

Keep upstream duty calculation, learned floor, cycle budget, restore, reset,
and automatic mode changes. Only specialize the heat request and the response
to an interrupted heating burn.
"""
from __future__ import annotations

import logging

from .const import MINIMUM_SETPOINT, PWM_IGNITION_TIMEOUT_SECONDS
from .device import DeviceState
from .entry_data import PwmConfig
from .pwm import PWM
from .types import HeatingSystem, PWMStatus

_LOGGER = logging.getLogger(__name__)


class HeatIntervalPWM(PWM):
    """Use the original PWM schedule with a high ignition request."""

    def __init__(self, config: PwmConfig, heating_system: HeatingSystem, maximum_setpoint: float):
        self._maximum_setpoint = maximum_setpoint
        self._startup_seconds = config.startup_seconds
        self._minimum_off_seconds = config.minimum_off_seconds
        self._last_observation_at = 0.0
        super().__init__(config, heating_system)

    def _calculate_duty_cycle(self, requested_setpoint: float, device_state: DeviceState) -> tuple[int, int]:
        on, off = super()._calculate_duty_cycle(requested_setpoint, device_state)
        # Preserve the zero-OFF saturation signal while ON: the existing
        # automatic mode logic uses it to leave PWM under high demand.
        if off > 0 or self.status == PWMStatus.OFF:
            off = max(off, self._minimum_off_seconds)
        return on, off

    def update(self, device_state: DeviceState, requested_setpoint: float, timestamp: float) -> None:
        self._last_observation_at = timestamp
        if not self.enabled:
            return

        if device_state.hot_water_active:
            # A DHW flame is not a heating ignition or heating flame loss.
            # Preserve any elapsed OFF phase; resume an interrupted ON phase
            # with a fresh ignition observation, not a new heating pause.
            if self.status == PWMStatus.ON:
                self._flame_on_at = None
                self._floor_observed_at = None
                self._waiting_for_flame_on = True
                self._last_update = timestamp
            return

        if self.status == PWMStatus.ON and device_state.flow_temperature is not None:
            flame_lost = self._flame_on_at is not None and not device_state.flame_active
            ignition_timed_out = (
                self._waiting_for_flame_on and not device_state.flame_active
                and timestamp - self._last_update >= PWM_IGNITION_TIMEOUT_SECONDS
            )
            if flame_lost or ignition_timed_out:
                # Use upstream suspension so the timestamp and cycle budget
                # are maintained, and do not reassert heat in this update.
                self.suspend(timestamp)
                self._duty_cycle = self._calculate_duty_cycle(requested_setpoint, device_state)
                _LOGGER.info("Ending PWM heat interval: %s",
                             "flame lost" if flame_lost else "ignition timeout")
                return

        super().update(device_state, requested_setpoint, timestamp)

    @property
    def phase(self) -> str:
        if self.status == PWMStatus.OFF:
            return "PAUSE"
        if self.status != PWMStatus.ON:
            return "IDLE"
        if self._flame_on_at is None:
            return "WAITING_FOR_IGNITION"
        if self._last_observation_at - self._flame_on_at < self._startup_seconds:
            return "STARTUP"
        return "REGULATION"

    def control_setpoint(self, requested_setpoint: float) -> float:
        if not self.enabled or self.status != PWMStatus.ON:
            return MINIMUM_SETPOINT
        if self.phase in ("WAITING_FOR_IGNITION", "STARTUP"):
            return self._maximum_setpoint
        return min(requested_setpoint, self._maximum_setpoint)
