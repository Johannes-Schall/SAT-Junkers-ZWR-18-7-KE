from __future__ import annotations

import logging
from typing import Any, Optional

from . import SatMqttCoordinator
from ...const import EMS_BOILER_MODEL_JUNKERS_ZWR_18_7_KE, MINIMUM_SETPOINT
from ...helpers import float_value
from ...types import HeaterState

DATA_ON = "on"
DATA_OFF = "off"
ON_VALUES = (DATA_ON, "ON", "On", True, 1, "1")

DATA_BOILER_DATA = "boiler_data"
DATA_FLAME_ACTIVE = "burngas"
DATA_DHW_SETPOINT = "dhw/seltemp"
DATA_CONTROL_SETPOINT = "selflowtemp"
DATA_SELECTED_BURNER_POWER = "selburnpow"
DATA_REL_MOD_LEVEL = "curburnpow"
DATA_BOILER_TEMPERATURE = "curflowtemp"
DATA_RETURN_TEMPERATURE = "rettemp"

DATA_DHW_ACTIVE = "tapwateractive"
DATA_DHW_CHARGING = "charging"
DATA_DHW_ENABLE = "tapactivated"
DATA_CENTRAL_HEATING = "heatingactive"
DATA_BOILER_CAPACITY = "nompower"

DATA_REL_MIN_MOD_LEVEL = "burnminpower"
DATA_MAX_REL_MOD_LEVEL_SETTING = "burnmaxpower"
DATA_SERVICE_CODE_NUMBER = "servicecodenumber"

DEFAULT_MINIMUM_POWER = 20

_LOGGER: logging.Logger = logging.getLogger(__name__)


class SatEmsMqttCoordinator(SatMqttCoordinator):
    """Class to manage to fetch data from an EMS-ESP gateway using MQTT."""

    _requested_maximum_power: Optional[int] = None

    @property
    def _uses_junkers_heat_demand(self) -> bool:
        return self._config.ems_boiler_model == EMS_BOILER_MODEL_JUNKERS_ZWR_18_7_KE

    @staticmethod
    def _is_on(value: Any) -> bool:
        return value in ON_VALUES

    @property
    def type(self) -> str:
        return "Energy Management System (via mqtt)"

    @property
    def supports_setpoint_management(self) -> bool:
        return True

    @property
    def supports_hot_water_setpoint_management(self) -> bool:
        return True

    @property
    def supports_maximum_setpoint_management(self) -> bool:
        return not self._uses_junkers_heat_demand

    @property
    def supports_relative_modulation(self) -> bool:
        return True

    @property
    def supports_relative_modulation_management(self) -> bool:
        return not self._uses_junkers_heat_demand

    @property
    def active(self) -> bool:
        return self._is_on(self.data.get(DATA_CENTRAL_HEATING))

    @property
    def flame_active(self) -> bool:
        return self._is_on(self.data.get(DATA_FLAME_ACTIVE))

    @property
    def hot_water_active(self) -> bool:
        activity_keys = (DATA_DHW_ACTIVE, f"dhw/{DATA_DHW_ACTIVE}", f"dhw/{DATA_DHW_CHARGING}", f"dhw{DATA_DHW_CHARGING}")
        activity = [self.data.get(key) for key in activity_keys if self.data.get(key) is not None]

        if activity:
            return any(self._is_on(value) for value in activity)

        for key in (DATA_DHW_ENABLE, f"dhw/{DATA_DHW_ENABLE}"):
            if (value := self.data.get(key)) is not None:
                return self._is_on(value)

        return False

    @property
    def supports_hot_water_management(self) -> bool:
        return True

    @property
    def fault_code(self) -> Optional[int]:
        if (code := float_value(self.data.get(DATA_SERVICE_CODE_NUMBER))) is None:
            return None

        return int(code)

    @property
    def hot_water_enabled(self) -> Optional[bool]:
        for key in (DATA_DHW_ENABLE, f"dhw/{DATA_DHW_ENABLE}"):
            if (value := self.data.get(key)) is not None:
                return self._is_on(value)

        return None

    @property
    def setpoint(self) -> Optional[float]:
        if (value := float_value(self.data.get(DATA_CONTROL_SETPOINT))) is None:
            return None

        if value == 0:
            return MINIMUM_SETPOINT

        if self._requested_setpoint is not None and round(self._requested_setpoint) == round(value):
            return self._requested_setpoint

        return value

    @property
    def hot_water_setpoint(self) -> Optional[float]:
        return float_value(self.data.get(DATA_DHW_SETPOINT))

    @property
    def boiler_temperature(self) -> Optional[float]:
        return float_value(self.data.get(DATA_BOILER_TEMPERATURE))

    @property
    def return_temperature(self) -> Optional[float]:
        return float_value(self.data.get(DATA_RETURN_TEMPERATURE))

    @property
    def relative_modulation_value(self) -> Optional[float]:
        return float_value(self.data.get(DATA_REL_MOD_LEVEL))

    @property
    def boiler_capacity(self) -> Optional[float]:
        return float_value(self.data.get(DATA_BOILER_CAPACITY))

    @property
    def minimum_relative_modulation_value(self) -> Optional[float]:
        return float_value(self.data.get(DATA_REL_MIN_MOD_LEVEL))

    @property
    def maximum_relative_modulation_value(self) -> Optional[float]:
        return float_value(self.data.get(DATA_MAX_REL_MOD_LEVEL_SETTING))

    @property
    def member_id(self) -> Optional[int]:
        # Not supported (yet)
        return None

    async def boot(self) -> None:
        # Nothing needs to be booted (yet)
        pass

    def get_tracked_entities(self) -> list[str]:
        return [DATA_BOILER_DATA]

    async def _async_publish_heating_demand(self, flow_temperature: int) -> None:
        """Send the flow setpoint and the temporary heating power request."""
        # Never change the configured heating power limit (burnmaxpower).
        power_limit = self.maximum_relative_modulation_value
        if flow_temperature > 0 and (power_limit is None or not 1 <= power_limit <= 100):
            _LOGGER.warning("No valid heating power limit received; requesting heating off")
            flow_temperature = 0

        await self._publish_command(f'{{"cmd": "selflowtemp", "value": {flow_temperature}}}')

        # Do not overwrite the boiler's DHW power request. Require explicit
        # activity data before writing a temporary power request.
        activity_keys = (DATA_DHW_ACTIVE, "dhw/charging", "dhw/active")
        if any(self._is_on(self.data.get(key)) for key in activity_keys):
            return
        if any(self.data.get(key) not in (DATA_OFF, "OFF", "Off", False, 0, "0") for key in activity_keys):
            return

        selected_power = int(power_limit) if flow_temperature > 0 else 0
        await self._publish_command(f'{{"cmd": "{DATA_SELECTED_BURNER_POWER}", "value": {selected_power}}}')

    async def async_set_control_setpoint(self, value: float) -> None:
        flow_temperature = 0 if value <= MINIMUM_SETPOINT else int(round(value))
        if self._uses_junkers_heat_demand:
            await self._async_publish_heating_demand(flow_temperature)
        else:
            await self._publish_command(f'{{"cmd": "selflowtemp", "value": {flow_temperature}}}')

        await super().async_set_control_setpoint(value)

    async def async_set_control_hot_water_setpoint(self, value: float) -> None:
        await self._publish_command(f'{{"cmd": "dhw/seltemp", "value": {value}}}')

        await super().async_set_control_hot_water_setpoint(value)

    async def async_set_hot_water_enabled(self, enabled: bool) -> None:
        await self._publish_command(f'{{"cmd": "dhw/{DATA_DHW_ENABLE}", "value": "{DATA_ON if enabled else DATA_OFF}"}}')

        await super().async_set_hot_water_enabled(enabled)

    async def async_set_control_thermostat_setpoint(self, value: float) -> None:
        # Not supported (yet)
        await super().async_set_control_thermostat_setpoint(value)

    async def _async_release(self) -> None:
        """Release heating and reset the standard modulation command cache."""
        self._requested_maximum_power = None
        await super()._async_release()

    async def _async_keep_released(self) -> None:
        """Repeat the off setpoint, as EMS boilers drop a flow setpoint that is not refreshed."""
        if self._uses_junkers_heat_demand:
            await self._async_publish_heating_demand(0)
        else:
            await self._publish_command('{"cmd": "selflowtemp", "value": 0}')

    async def async_set_heater_state(self, state: HeaterState) -> None:
        """Heat demand is sent through the setpoint command."""
        await super().async_set_heater_state(state)

    async def async_set_control_max_relative_modulation(self, value: int) -> None:
        if self._uses_junkers_heat_demand:
            # Preserve the configured heating power on this model.
            return

        minimum_power = self.minimum_relative_modulation_value or DEFAULT_MINIMUM_POWER
        maximum_power = max(value, int(minimum_power))
        reported_power = self.maximum_relative_modulation_value

        if maximum_power != self._requested_maximum_power or (reported_power is not None and reported_power != maximum_power):
            await self._publish_command(f'{{"cmd": "burnmaxpower", "value": {maximum_power}}}')
            self._requested_maximum_power = maximum_power

        await super().async_set_control_max_relative_modulation(value)

    async def async_set_control_max_setpoint(self, value: float) -> None:
        if self._uses_junkers_heat_demand:
            # Preserve the configured maximum heating temperature on this model.
            return

        await self._publish_command(f'{{"cmd": "heatingtemp", "value": {value}}}')

        await super().async_set_control_max_setpoint(value)

    def _get_topic_for_subscription(self, key: str) -> str:
        return f"{self._topic}/{key}"

    def _get_topic_for_publishing(self) -> str:
        return f"{self._topic}/boiler"

    def _normalize_payload(self, key: str, payload: Any) -> dict[str, Any]:
        if isinstance(payload, dict):
            normalized: dict[str, Any] = {}

            for name, value in payload.items():
                if isinstance(value, dict):
                    for nested_name, nested_value in value.items():
                        normalized[f"{name}/{nested_name}"] = nested_value
                else:
                    normalized[name] = value

            return normalized

        return {key: payload}
