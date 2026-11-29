"""Replay reduced boiler telemetry without mocking the PWM state machine.

The readings are from the November 29 trial. Polling and command timestamps
are approximate; this is an open-loop replay, not a thermodynamic simulation.
"""
from dataclasses import replace
import json
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.core import State

from custom_components.sat.const import (
    CONF_DEVICE,
    CONF_EMS_BOILER_MODEL,
    CONF_MODE,
    CONF_MQTT_TOPIC,
    CONF_FORCE_PULSE_WIDTH_MODULATION,
    EMS_BOILER_MODEL_JUNKERS_ZWR_18_7_KE,
    CONF_MAXIMUM_SETPOINT,
    CONF_PWM_HEAT_INTERVALS,
    CONF_PWM_MINIMUM_OFF_SECONDS,
    CONF_PWM_STARTUP_SECONDS,
    MINIMUM_SETPOINT,
)
from custom_components.sat.coordinator.fake import SatFakeCoordinator
from custom_components.sat.coordinator.mqtt.ems import SatEmsMqttCoordinator
from custom_components.sat.entry_data import SatMode
from custom_components.sat.device import DeviceState
from custom_components.sat.heating_control import HeatingDemand, SatHeatingControl
from custom_components.sat.helpers import timestamp
from custom_components.sat.types import PWMStatus
from tests.const import make_config


class Trace:
    def __init__(self, hass, monkeypatch, options=None):
        self.start = timestamp()
        self.now = self.start
        config = make_config(options={
            CONF_FORCE_PULSE_WIDTH_MODULATION: True,
            CONF_MAXIMUM_SETPOINT: 68.0,
            **(options or {}),
        })
        self.coordinator = SatFakeCoordinator(hass, config)
        self.control = SatHeatingControl(hass, self.coordinator, config)
        self.state = DeviceState(
            flame_active=False, hot_water_active=False, central_heating=False,
            setpoint=None, flow_temperature=26.2, return_temperature=None,
            max_modulation_level=37, relative_modulation_level=0,
        )
        monkeypatch.setattr(type(self.coordinator), "state", property(lambda _: self.state))
        monkeypatch.setattr("custom_components.sat.heating_control.timestamp", lambda: self.now)

    async def step(self, seconds, flow, flame, demand=47.8, *, dhw=False, valves=True):
        self.now = self.start + seconds
        if flame and not self.state.flame_active:
            self.control._device_tracker._last_flame_on_at = self.now
        if not flame and self.state.flame_active:
            self.control._device_tracker._last_flame_off_at = self.now
        self.state = replace(
            self.state, flow_temperature=flow, flame_active=flame,
            central_heating=flame and not dhw, hot_water_active=dhw,
            setpoint=self.coordinator.setpoint,
        )
        await self.control.update(HeatingDemand(
            timestamp=self.now, valves_open=valves, hvac_mode=HVACMode.HEAT,
            requested_setpoint=demand, outside_temperature=0.0,
        ))
        assert self.coordinator.setpoint == self.control.control_setpoint
        return self.control.control_setpoint


@pytest.mark.parametrize(
    ("pre_flow", "requested", "ignition_flow", "flow_after_20s"),
    [(28.6, 43.7, 30.0, 43.5), (26.2, 47.8, 26.1, 40.5)],
)
async def test_legacy_pwm_ignition_replay(hass, monkeypatch, pre_flow, requested, ignition_flow, flow_after_20s):
    trace = Trace(hass, monkeypatch)
    # At 13:26 the starting request was above room demand; at 14:26 below.
    initial = min(pre_flow + 18, 68)
    assert await trace.step(0, pre_flow, False, requested) == pytest.approx(initial)
    assert await trace.step(10, ignition_flow, True, requested) == pytest.approx(initial)
    assert await trace.step(20, (ignition_flow + flow_after_20s) / 2, True, requested) == pytest.approx(initial)
    assert await trace.step(30, flow_after_20s, True, requested) == pytest.approx(flow_after_20s - 1)


async def test_legacy_pwm_reasserts_heat_after_short_burn(hass, monkeypatch):
    trace = Trace(hass, monkeypatch)
    await trace.step(0, 26.2, False)
    await trace.step(10, 26.1, True)
    await trace.step(20, 33.0, True)
    assert await trace.step(30, 40.5, True) == pytest.approx(39.5)
    # 14:26:35: burner stops at 48 C; SAT raises the request again.
    assert await trace.step(40, 48.0, False, 48.2) == pytest.approx(66.0)
    assert trace.control.pwm_state.status == PWMStatus.ON
    assert await trace.step(50, 45.3, False, 48.2) == pytest.approx(63.3)

def interval_trace(hass, monkeypatch):
    return Trace(hass, monkeypatch, {
        CONF_FORCE_PULSE_WIDTH_MODULATION: False,
        CONF_PWM_HEAT_INTERVALS: True,
        CONF_PWM_STARTUP_SECONDS: 120,
        CONF_PWM_MINIMUM_OFF_SECONDS: 600,
    })


async def test_interval_pwm_replays_short_burn_and_withdraws_request(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26.2, False) == 68
    assert await trace.step(10, 26.1, True) == 68
    assert await trace.step(20, 33, True) == 68
    assert await trace.step(30, 40.5, True) == 68
    # Even if the boiler were still to stop, it must not receive a retry
    # through the old flame-off offset logic.
    assert await trace.step(40, 48, False, 48.2) == MINIMUM_SETPOINT
    assert trace.control.pwm_state.status == PWMStatus.OFF
    assert await trace.step(50, 45.3, False, 48.2) == MINIMUM_SETPOINT
    assert await trace.step(220, 30, False, 68) == MINIMUM_SETPOINT
    assert await trace.step(909, 26, False, 68) == MINIMUM_SETPOINT
    assert await trace.step(910, 26, False, 68) == 68


async def test_interval_pwm_start_then_follow_demand_not_flow(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26.2, False) == 68
    assert await trace.step(10, 30, True) == 68
    assert await trace.step(129, 64, True, 48) == 68
    assert await trace.step(130, 65, True, 48) == 48
    assert await trace.step(140, 66, True, 46) == 46
    assert await trace.step(150, 68, False, 46) == MINIMUM_SETPOINT
    assert await trace.step(330, 32, False, 68) == MINIMUM_SETPOINT


async def test_interval_pwm_high_demand_does_not_disable_pwm_or_interrupt_stable_burn(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 30, False, 68) == 68
    assert await trace.step(10, 30, True, 68) == 68
    assert await trace.step(2000, 64, True, 68) == 68
    assert trace.control.pwm_state.enabled
    assert await trace.step(2010, 69, False, 68) == MINIMUM_SETPOINT
    assert await trace.step(2609, 30, False, 68) == MINIMUM_SETPOINT
    assert await trace.step(2610, 30, False, 68) == 68


async def test_interval_pwm_planned_pause_and_reopening_valves(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26, False, 40) == 68
    assert await trace.step(10, 28, True, 40) == 68
    on = trace.control.pwm_state.on_time_seconds
    assert await trace.step(10 + on, 42, True, 40) == MINIMUM_SETPOINT
    assert trace.control.pwm_state.status == PWMStatus.OFF
    assert await trace.step(20 + on, 41, False, 40, valves=False) == MINIMUM_SETPOINT
    assert await trace.step(30 + on, 39, False, 68) == MINIMUM_SETPOINT


async def test_interval_pwm_dhw_and_missing_telemetry(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26, False) == 68
    assert await trace.step(10, 30, True) == 68
    assert await trace.step(20, 55, True, dhw=True) == MINIMUM_SETPOINT
    assert await trace.step(2000, 75, True, dhw=True) == MINIMUM_SETPOINT
    assert await trace.step(2010, 75, True) == MINIMUM_SETPOINT
    assert await trace.step(2020, None, False) == MINIMUM_SETPOINT
    assert await trace.step(2030, 35, False) == 68


async def test_interval_pwm_no_ignition_timeout(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26, False) == 68
    assert await trace.step(599, 26, False) == 68
    assert await trace.step(600, 26, False) == MINIMUM_SETPOINT
    assert await trace.step(780, 26, False) == MINIMUM_SETPOINT

async def test_interval_pwm_restart_does_not_immediately_reignite(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    monkeypatch.setattr("custom_components.sat.interval_pwm.timestamp", lambda: trace.start)
    trace.control.restore(State("climate.test", "heat", {
        "setpoint": 68, "pulse_width_modulation_state": "ON",
    }))
    assert await trace.step(0, 55, False, 68) == MINIMUM_SETPOINT
    assert await trace.step(899, 26, False, 68) == MINIMUM_SETPOINT
    assert await trace.step(900, 26, False, 68) == 68


async def test_interval_pwm_ems_commands_follow_actual_burn_and_preserve_dhw(hass, monkeypatch):
    config = make_config(
        data={CONF_MODE: SatMode.MQTT_EMS, CONF_DEVICE: "ems-esp", CONF_MQTT_TOPIC: "ems-esp"},
        options={
            CONF_EMS_BOILER_MODEL: EMS_BOILER_MODEL_JUNKERS_ZWR_18_7_KE,
            CONF_MAXIMUM_SETPOINT: 68.0,
            CONF_PWM_HEAT_INTERVALS: True,
        },
    )
    monkeypatch.setattr("custom_components.sat.coordinator.mqtt.Store", lambda *a, **kw: AsyncMock())
    coordinator = SatEmsMqttCoordinator(hass, config)
    coordinator.data.update({"burnmaxpower": 37, "tapwateractive": "off", "dhw/charging": "off", "dhw/active": "off"})
    commands = AsyncMock()
    monkeypatch.setattr(coordinator, "_publish_command", commands)
    control = SatHeatingControl(hass, coordinator, config)
    start = timestamp()

    async def step(seconds, flow, flame, dhw=False):
        coordinator.data.update({
            "curflowtemp": flow, "burngas": "on" if flame else "off",
            "heatingactive": "on" if flame and not dhw else "off",
            "tapwateractive": "on" if dhw else "off",
            "dhw/active": "on" if dhw else "off",
        })
        commands.reset_mock()
        await control.update(HeatingDemand(
            timestamp=start + seconds, valves_open=True, hvac_mode=HVACMode.HEAT,
            requested_setpoint=47.8, outside_temperature=0,
        ))
        return [json.loads(call.args[0]) for call in commands.await_args_list]

    assert await step(0, 26.2, False) == [
        {"cmd": "selflowtemp", "value": 68}, {"cmd": "selburnpow", "value": 37},
    ]
    assert await step(10, 26.1, True) == [
        {"cmd": "selflowtemp", "value": 68}, {"cmd": "selburnpow", "value": 37},
    ]
    assert await step(40, 48, False) == [
        {"cmd": "selflowtemp", "value": 0}, {"cmd": "selburnpow", "value": 0},
    ]
    assert await step(220, 30, False) == [
        {"cmd": "selflowtemp", "value": 0}, {"cmd": "selburnpow", "value": 0},
    ]
    assert await step(230, 75, True, dhw=True) == [
        {"cmd": "selflowtemp", "value": 0},
    ]


async def test_interval_pwm_reduces_restarts_in_simplified_feedback_model(hass, monkeypatch):
    # Deliberately simplified plant, not a calibrated Junkers model:
    # 10 s steps, 5 K switching hysteresis, 180 s lockout, initial surge.
    async def run(trace):
        flow, flame, command = 26.2, False, MINIMUM_SETPOINT
        starts, ignition, last_stop = 0, 0, -3600
        for now in range(0, 3600, 10):
            if flame:
                flow += 7.2 if now - ignition <= 30 else 0.7
                if command <= MINIMUM_SETPOINT or flow > command + 5:
                    flame, last_stop = False, now
            else:
                flow -= min(3, max(0, (flow - 26) * 0.1))
                if command > MINIMUM_SETPOINT and flow <= command - 5 and now - last_stop >= 180:
                    flame, ignition = True, now
                    starts += 1
            command = await trace.step(now, flow, flame)
        return starts

    legacy_starts = await run(Trace(hass, monkeypatch))
    interval_starts = await run(interval_trace(hass, monkeypatch))
    assert 0 < interval_starts <= 4
    assert interval_starts < legacy_starts
