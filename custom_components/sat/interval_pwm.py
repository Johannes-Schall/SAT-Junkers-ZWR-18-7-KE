"""Opt-in heat interval PWM with explicit start, regulation and pause phases.

The controller requests heat only; the boiler retains ignition, modulation,
limits and protective shutdowns. Do not confuse request intervals with burns.
"""
from __future__ import annotations

import logging
from math import ceil, isfinite

from homeassistant.core import State

from .const import COLD_SETPOINT, MINIMUM_SETPOINT, PWM_IGNITION_TIMEOUT_SECONDS
from .device import DeviceState
from .entry_data import PwmConfig
from .helpers import timestamp
from .pwm import PWM
from .types import HeatingSystem, PWMStatus

_LOGGER = logging.getLogger(__name__)


class HeatIntervalPWM(PWM):
    """Schedule heat intervals; never reassert demand after a lost flame."""

    def __init__(self, config: PwmConfig, heating_system: HeatingSystem, maximum_setpoint: float):
        self._maximum_setpoint = maximum_setpoint
        self._startup_seconds = max(0, min(180, config.startup_seconds))
        self._minimum_off_seconds = max(180, min(1800, config.minimum_off_seconds))
        self._period = 3600 / max(1, config.cycles_per_hour)
        self._last_burn_seconds = 0.0
        self._last_observation_at = 0.0
        super().__init__(config, heating_system)

    def reset(self) -> None:
        # A runtime reset must not erase a cooling interval or the start budget.
        if hasattr(self, "_status"):
            self.suspend(timestamp())
            return
        super().reset()

    def restore(self, state: State) -> None:
        """Never resume a possibly interrupted heat interval after restart."""
        self.enable()
        try:
            had_heat_request = float(state.attributes.get("setpoint") or 0) > COLD_SETPOINT
        except (TypeError, ValueError):
            had_heat_request = False
        if had_heat_request or state.attributes.get("pulse_width_modulation_state") in ("ON", "OFF"):
            self._status = PWMStatus.OFF
            self._last_update = timestamp()
            self._last_burn_seconds = 0.0
            self._cycle_starts = [self._last_update]

    def suspend(self, now: float) -> None:
        self._last_observation_at = now
        if self._status == PWMStatus.ON:
            self._finish(now, "heat demand withdrawn")

    def _finish(self, now: float, reason: str) -> None:
        self._last_burn_seconds = (
            max(0.0, now - self._flame_on_at) if self._flame_on_at is not None else 0.0
        )
        self._status = PWMStatus.OFF
        self._last_update = now
        self._waiting_for_flame_on = False
        self._flame_on_at = None
        _LOGGER.info("Heat interval ended: %s (flame %.0fs)", reason, self._last_burn_seconds)

    def _duty(self, requested_setpoint: float) -> float:
        base = self._heating_system.base_offset
        return max(0.0, min(1.0, (requested_setpoint - base) / max(1.0, self._maximum_setpoint - base)))

    def _plan(self, duty: float) -> tuple[int, int]:
        # At full load, allow an established burn to continue without a
        # scheduled stop. A real flame loss still ends that interval.
        if duty >= 1:
            return 0, 0
        if duty <= 0:
            return 0, int(self._period)
        on = ceil(max(self._startup_seconds, 180, self._period * duty,
                      self._minimum_off_seconds * duty / (1 - duty)))
        return on, ceil(max(self._minimum_off_seconds, on * (1 - duty) / duty))

    def _pause_seconds(self, duty: float) -> int:
        # Base the pause on the actual burn, not the originally planned
        # interval. Increased demand may shorten it, but never below the
        # minimum pause or the nominal cycle period.
        proportional = self._last_burn_seconds * (1 - duty) / duty if duty > 0 else 0
        return ceil(max(self._minimum_off_seconds, self._period - self._last_burn_seconds, proportional))

    def update(self, device_state: DeviceState, requested_setpoint: float, timestamp: float) -> None:
        self._last_observation_at = timestamp
        if not self.enabled:
            return

        duty = self._duty(requested_setpoint) if isfinite(requested_setpoint) else 0.0
        self._last_duty_cycle_percentage = duty

        # Missing telemetry and domestic hot water must not start a heating
        # interval. A DHW flame is not a successful space-heating ignition.
        if (device_state.hot_water_active or device_state.flow_temperature is None
                or not isfinite(device_state.flow_temperature) or duty <= 0):
            self.suspend(timestamp)
            return

        self._cycle_starts = [start for start in self._cycle_starts if timestamp - start < 3600]
        on, off = self._plan(duty)

        if self.status == PWMStatus.ON:
            self._duty_cycle = (on, off)
            if self._flame_on_at is None:
                if device_state.flame_active:
                    self._flame_on_at = timestamp
                    self._waiting_for_flame_on = False
                elif timestamp - self._last_update >= PWM_IGNITION_TIMEOUT_SECONDS:
                    self._finish(timestamp, "ignition timeout")
                return

            if not device_state.flame_active:
                self._finish(timestamp, "flame lost before request was withdrawn")
                self._duty_cycle = (on, self._pause_seconds(duty))
                return

            if off > 0 and timestamp - self._flame_on_at >= on:
                self._finish(timestamp, "planned heating time elapsed")
                self._duty_cycle = (on, self._pause_seconds(duty))
            return

        if self.status == PWMStatus.OFF:
            pause = self._pause_seconds(duty)
            self._duty_cycle = (on, pause)
            if timestamp - self._last_update < pause:
                return

        # Do not adopt or boost an unrelated flame (including a DHW
        # transition), and do not issue another request beyond the budget.
        if device_state.flame_active or self.cycles_this_hour >= self._config.cycles_per_hour:
            return

        self._status = PWMStatus.ON
        self._last_update = timestamp
        self._flame_on_at = None
        self._waiting_for_flame_on = True
        self._duty_cycle = (on, off)
        self._cycle_starts.append(timestamp)
        _LOGGER.info("Starting heat interval: duty %.1f%%, on=%ds, off=%ds", duty * 100, on, off)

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

    def control_setpoint(self, requested_setpoint: float, now: float) -> float:
        if not self.enabled or self.status != PWMStatus.ON:
            return MINIMUM_SETPOINT

        # High request before ignition and for a bounded period after the
        # observed ignition; no forced burner runtime if the flame goes out.
        if self._flame_on_at is None or now - self._flame_on_at < self._startup_seconds:
            return self._maximum_setpoint

        # Do not chase measured flow temperature. Let the boiler regulate
        # to the current demand, without exceeding the configured limit.
        return max(MINIMUM_SETPOINT, min(requested_setpoint, self._maximum_setpoint))
