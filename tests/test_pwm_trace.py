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
    CONF_PWM_START_SETPOINT_CELSIUS,
    CONF_MODULATION_SUPPRESSION_DELAY_SECONDS,
    CONF_MODULATION_SUPPRESSION_OFFSET_CELSIUS,
    MINIMUM_SETPOINT,
)
from custom_components.sat.coordinator.fake import SatFakeCoordinator
from custom_components.sat.coordinator.mqtt.ems import SatEmsMqttCoordinator
from custom_components.sat.entry_data import PwmConfig, SatMode
from custom_components.sat.interval_pwm import HeatIntervalPWM
from custom_components.sat.pwm import PWM
from custom_components.sat.device import DeviceState
from custom_components.sat.heating_control import HeatingDemand, SatHeatingControl
from custom_components.sat.helpers import timestamp
from custom_components.sat.types import CycleClassification, CycleControlMode, HeatingSystem, PWMStatus, RelativeModulationState
from tests.test_pwm import _make_cycle
from tests.const import make_config


class Trace:
    def __init__(self, hass, monkeypatch, options=None):
        self.start = timestamp()
        self.now = self.start
        config = make_config(options={
            CONF_FORCE_PULSE_WIDTH_MODULATION: True,
            CONF_MAXIMUM_SETPOINT: 68.0,
            CONF_PWM_START_SETPOINT_CELSIUS: 65.0,
            CONF_MODULATION_SUPPRESSION_DELAY_SECONDS: 20,
            CONF_MODULATION_SUPPRESSION_OFFSET_CELSIUS: 1.0,
            CONF_PWM_MINIMUM_OFF_SECONDS: 600,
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
async def test_native_pwm_ignition_replay(hass, monkeypatch, pre_flow, requested, ignition_flow, flow_after_20s):
    trace = Trace(hass, monkeypatch)
    # Native PWM uses a fixed ignition request, independent of flow.
    initial = 65.0
    assert await trace.step(0, pre_flow, False, requested) == pytest.approx(initial)
    assert await trace.step(10, ignition_flow, True, requested) == pytest.approx(initial)
    assert await trace.step(20, (ignition_flow + flow_after_20s) / 2, True, requested) == pytest.approx(initial)
    assert await trace.step(30, flow_after_20s, True, requested) == pytest.approx(flow_after_20s - 1)


async def test_native_pwm_withdraws_heat_after_short_burn(hass, monkeypatch):
    trace = Trace(hass, monkeypatch)
    await trace.step(0, 26.2, False)
    await trace.step(10, 26.1, True)
    await trace.step(20, 33.0, True)
    assert await trace.step(30, 40.5, True) == pytest.approx(39.5)
    # The physical burn ended after 30 seconds; enforce a real pause.
    assert await trace.step(40, 48.0, False, 48.2) == MINIMUM_SETPOINT
    assert trace.control.pwm_state.status == PWMStatus.OFF
    assert trace.control.pwm_state.last_burn_seconds == pytest.approx(30.0)
    assert await trace.step(50, 45.3, False, 48.2) == MINIMUM_SETPOINT
    assert await trace.step(639, 26.0, False, 48.2) == MINIMUM_SETPOINT
    # Even after the pause has elapsed, hot flow must block ignition.
    assert await trace.step(640, 50.0, False, 48.2) == MINIMUM_SETPOINT
    assert await trace.step(650, 26.0, False, 48.2) == 65.0

def interval_trace(hass, monkeypatch, *, forced=True):
    return Trace(hass, monkeypatch, {
        CONF_FORCE_PULSE_WIDTH_MODULATION: forced,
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
    assert await trace.step(639, 26, False, 68) == MINIMUM_SETPOINT
    assert await trace.step(640, 26, False, 68) == 68


async def test_interval_pwm_start_then_follow_demand_not_flow(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26.2, False) == 68
    assert await trace.step(10, 30, True) == 68
    assert await trace.step(129, 64, True, 48) == 68
    assert await trace.step(130, 65, True, 48) == 48
    assert await trace.step(140, 66, True, 46) == 46
    assert await trace.step(150, 68, False, 46) == MINIMUM_SETPOINT
    assert await trace.step(330, 32, False, 68) == MINIMUM_SETPOINT


async def test_interval_pwm_automatic_maximum_demand_returns_to_continuous(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch, forced=False)
    trace.control.enable_pwm()
    assert await trace.step(0, 30, False, 45) == 68
    assert await trace.step(10, 30, True, 45) == 68
    assert await trace.step(20, 40, True, 68) == 68
    assert not trace.control.pwm_state.enabled
    assert trace.control.pwm_phase == "CONTINUOUS"


async def test_interval_pwm_manual_disable_and_cycle_classification(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch, forced=False)
    trace.control.enable_pwm()
    assert await trace.step(0, 30, False, 45) == 68
    trace.control.disable_pwm()
    assert await trace.step(10, 30, False, 45) == 45
    assert not trace.control.pwm_state.enabled

    # The original completed-cycle policy remains active.
    trace.control._pwm.on_cycle_end(_make_cycle(
        CycleClassification.OVERSHOOT, control_mode=CycleControlMode.CONTINUOUS))
    assert trace.control.pwm_state.enabled
    trace.control._pwm.on_cycle_end(_make_cycle(CycleClassification.UNDERHEAT))
    assert not trace.control.pwm_state.enabled


async def test_interval_pwm_planned_pause_and_reopening_valves(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26, False, 40) == 68
    assert await trace.step(10, 28, True, 40) == 68
    # The learned floor and planned on-time can change as water warms.
    await trace.step(190, 42, True, 40)
    on = trace.control.pwm_state.on_time_seconds
    assert await trace.step(10 + on, 42, True, 40) == MINIMUM_SETPOINT
    assert trace.control.pwm_state.status == PWMStatus.OFF
    assert await trace.step(20 + on, 41, False, 40, valves=False) == MINIMUM_SETPOINT
    assert await trace.step(30 + on, 39, False, 68) == MINIMUM_SETPOINT


async def test_interval_pwm_dhw_does_not_create_new_pause(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26, False) == 68
    assert await trace.step(10, 30, True) == 68
    # Upstream heating-control policy retains the setpoint during DHW;
    # the adapter protects the DHW power request.
    assert await trace.step(20, 55, True, dhw=True) == 68
    assert await trace.step(2000, 75, True, dhw=True) == 68
    assert trace.control.pwm_state.status == PWMStatus.ON
    assert await trace.step(2010, 50, False) == 68
    assert await trace.step(2020, 50, True) == 68
    assert trace.control.pwm_phase == "STARTUP"


async def test_interval_pwm_missing_values_keeps_upstream_behavior(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26, False) == 68
    await trace.step(10, None, False)
    assert trace.control.pwm_state.status == PWMStatus.IDLE

async def test_interval_pwm_no_ignition_timeout(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    assert await trace.step(0, 26, False) == 68
    assert await trace.step(599, 26, False) == 68
    assert await trace.step(600, 26, False) == MINIMUM_SETPOINT
    assert await trace.step(780, 26, False) == MINIMUM_SETPOINT

@pytest.mark.parametrize("elapsed", [0, 300, 599, 600, 900, 1800])
async def test_interval_pwm_restart_preserves_elapsed_pause(hass, monkeypatch, elapsed):
    trace = interval_trace(hass, monkeypatch)
    trace.control.restore(State("climate.test", "heat", {
        "setpoint": MINIMUM_SETPOINT,
        "pulse_width_modulation_enabled": True,
        "pulse_width_modulation_state": "OFF",
        "pulse_width_modulation_switched_at": trace.start - elapsed,
        "pulse_width_modulation_effective_on_temperature": 50.0,
    }))
    assert trace.control.pwm_state.effective_on_temperature == 50
    assert trace.control.pwm_state.last_switched_at == trace.start - elapsed
    assert trace.control._pwm.cycles_this_hour == 0
    # At this demand upstream off-time is 450s, raised to the selected 600s.
    demand = 27.2 + (50 - 27.2) * 0.5
    expected = 68 if elapsed >= 600 else MINIMUM_SETPOINT
    assert await trace.step(0, 26, False, demand) == expected
    if elapsed < 600:
        assert await trace.step(599 - elapsed, 26, False, demand) == MINIMUM_SETPOINT
        assert await trace.step(600 - elapsed, 26, False, demand) == 68


async def test_interval_pwm_restore_on_uses_original_timestamp_and_budget(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    trace.control.restore(State("climate.test", "heat", {
        "setpoint": 68,
        "pulse_width_modulation_enabled": True,
        "pulse_width_modulation_state": "ON",
        "pulse_width_modulation_switched_at": trace.start - 900,
        "pulse_width_modulation_effective_on_temperature": 50,
    }))
    assert trace.control._pwm._cycle_starts == [trace.start - 900]
    assert await trace.step(0, 26, False, 40) == 68


async def test_interval_pwm_restore_without_phase_does_not_invent_pause(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    trace.control.restore(State("climate.test", "heat", {"setpoint": 68}))
    assert await trace.step(0, 26, False, 40) == 68


@pytest.mark.parametrize("ratio", [0.0, 0.02, 0.05, 0.15, 0.5, 0.85, 0.95, 0.999, 1.0])
@pytest.mark.parametrize("flame", [False, True])
def test_interval_pwm_duty_matches_upstream_except_approved_pause(ratio, flame):
    cfg = PwmConfig(4, 780, 100, False, True, 120, 600)
    upstream = PWM(cfg, HeatingSystem.RADIATORS)
    interval = HeatIntervalPWM(cfg, HeatingSystem.RADIATORS, 68)
    for controller in (upstream, interval):
        controller._effective_on_temperature = 50
        controller._status = PWMStatus.ON
    state = DeviceState(
        flame_active=flame, hot_water_active=False, central_heating=flame,
        setpoint=50, flow_temperature=50, return_temperature=None,
        max_modulation_level=37, relative_modulation_level=50,
    )
    demand = 27.2 + ratio * (50 - 27.2)
    on, off = upstream._calculate_duty_cycle(demand, state)
    assert interval._calculate_duty_cycle(demand, state) == (on, max(off, 600) if off else 0)
    assert interval.state.last_duty_cycle_percentage == upstream.state.last_duty_cycle_percentage


async def test_interval_pwm_learns_floor_and_preserves_reset(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    await trace.step(0, 26, False)
    await trace.step(10, 30, True)
    await trace.step(190, 52, True)
    assert trace.control.pwm_state.effective_on_temperature == 52
    trace.control.reset()
    assert trace.control.pwm_state.status == PWMStatus.IDLE
    assert trace.control.pwm_state.effective_on_temperature == 52
    assert trace.control._pwm.cycles_this_hour == 0


async def test_interval_pwm_restores_original_modulation_state(hass, monkeypatch):
    trace = interval_trace(hass, monkeypatch)
    await trace.step(0, 26, False)
    assert trace.control.relative_modulation_state == RelativeModulationState.OFF


async def test_interval_pwm_ems_commands_follow_actual_burn_and_preserve_dhw(hass, monkeypatch):
    config = make_config(
        data={CONF_MODE: SatMode.MQTT_EMS, CONF_DEVICE: "ems-esp", CONF_MQTT_TOPIC: "ems-esp"},
        options={
            CONF_EMS_BOILER_MODEL: EMS_BOILER_MODEL_JUNKERS_ZWR_18_7_KE,
            CONF_MAXIMUM_SETPOINT: 68.0,
            CONF_PWM_HEAT_INTERVALS: True,
            CONF_FORCE_PULSE_WIDTH_MODULATION: True,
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

    native_starts = await run(Trace(hass, monkeypatch))
    interval_starts = await run(interval_trace(hass, monkeypatch))
    assert 0 < interval_starts <= 4
    assert interval_starts < native_starts
