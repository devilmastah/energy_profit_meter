from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.storage import Store

from .const import (
    DOMAIN,
    STORAGE_KEY,
    STORAGE_VERSION,
    CONF_PREFIX,
    CONF_MODE,
    CONF_POWER_SIGNED,
    CONF_POWER_USAGE,
    CONF_POWER_PRODUCTION,
    CONF_PRICE_BUY,
    CONF_PRICE_SELL,
    CONF_DEADBAND_W,
    MODE_SIGNED,
    MODE_SPLIT,
)


PERIODS = ("daily", "weekly", "monthly", "yearly")


def _as_float(state: Any) -> float | None:
    try:
        if state is None:
            return None
        return float(state)
    except (ValueError, TypeError):
        return None


def _now_local(hass: HomeAssistant) -> datetime:
    # Home Assistant stores timezone in hass.config.time_zone
    # datetime.now() with tz gives correct local boundaries if we use HA's timezone
    import zoneinfo
    tz = zoneinfo.ZoneInfo(hass.config.time_zone)
    return datetime.now(tz=tz)


def _period_key(dt: datetime, period: str) -> str:
    # dt must be local timezone aware
    if period == "daily":
        return dt.strftime("%Y-%m-%d")
    if period == "weekly":
        iso_year, iso_week, _ = dt.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    if period == "monthly":
        return dt.strftime("%Y-%m")
    if period == "yearly":
        return dt.strftime("%Y")
    raise ValueError(f"Unknown period: {period}")


@dataclass
class Totals:
    usage_kwh: dict[str, float]
    prod_kwh: dict[str, float]
    usage_cost: dict[str, float]
    prod_profit: dict[str, float]
    last_ts: float | None
    last_usage_w: float
    last_prod_w: float
    last_buy: float
    last_sell: float
    keys: dict[str, str]


def _empty_totals() -> Totals:
    return Totals(
        usage_kwh={p: 0.0 for p in PERIODS},
        prod_kwh={p: 0.0 for p in PERIODS},
        usage_cost={p: 0.0 for p in PERIODS},
        prod_profit={p: 0.0 for p in PERIODS},
        last_ts=None,
        last_usage_w=0.0,
        last_prod_w=0.0,
        last_buy=0.0,
        last_sell=0.0,
        keys={p: "" for p in PERIODS},
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    prefix = entry.data[CONF_PREFIX].strip().lower()
    mode = entry.data[CONF_MODE]
    deadband_w = float(entry.data.get(CONF_DEADBAND_W, 2.0))

    ent_signed = entry.data.get(CONF_POWER_SIGNED)
    ent_usage = entry.data.get(CONF_POWER_USAGE)
    ent_prod = entry.data.get(CONF_POWER_PRODUCTION)
    ent_buy = entry.data[CONF_PRICE_BUY]
    ent_sell = entry.data[CONF_PRICE_SELL]

    store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}_{entry.entry_id}.json")

    saved = await store.async_load()
    totals = _empty_totals()
    if isinstance(saved, dict):
        try:
            totals.usage_kwh.update(saved.get("usage_kwh", {}))
            totals.prod_kwh.update(saved.get("prod_kwh", {}))
            totals.usage_cost.update(saved.get("usage_cost", {}))
            totals.prod_profit.update(saved.get("prod_profit", {}))
            totals.last_ts = saved.get("last_ts")
            totals.last_usage_w = float(saved.get("last_usage_w", 0.0))
            totals.last_prod_w = float(saved.get("last_prod_w", 0.0))
            totals.last_buy = float(saved.get("last_buy", 0.0))
            totals.last_sell = float(saved.get("last_sell", 0.0))
            totals.keys.update(saved.get("keys", {}))
        except Exception:
            totals = _empty_totals()

    calc = EnergyProfitCalculator(
        hass=hass,
        entry=entry,
        store=store,
        totals=totals,
        prefix=prefix,
        mode=mode,
        deadband_w=deadband_w,
        ent_signed=ent_signed,
        ent_usage=ent_usage,
        ent_prod=ent_prod,
        ent_buy=ent_buy,
        ent_sell=ent_sell,
    )

    sensors: list[SensorEntity] = []
    for period in PERIODS:
        sensors.append(EnergySensor(calc, prefix, period, "energy_usage"))
        sensors.append(EnergySensor(calc, prefix, period, "energy_production"))
        sensors.append(EnergySensor(calc, prefix, period, "energy_usage_minus_production"))
        sensors.append(MoneySensor(calc, prefix, period, "energy_usage_cost"))
        sensors.append(MoneySensor(calc, prefix, period, "energy_production_profit"))
        sensors.append(MoneySensor(calc, prefix, period, "energy_production_cost_minus_profit"))

    async_add_entities(sensors)

    await calc.async_start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = calc


class EnergyProfitCalculator:
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        store: Store,
        totals: Totals,
        prefix: str,
        mode: str,
        deadband_w: float,
        ent_signed: str | None,
        ent_usage: str | None,
        ent_prod: str | None,
        ent_buy: str,
        ent_sell: str,
    ):
        self.hass = hass
        self.entry = entry
        self.store = store
        self.totals = totals

        self.prefix = prefix
        self.mode = mode
        self.deadband_w = deadband_w

        self.ent_signed = ent_signed
        self.ent_usage = ent_usage
        self.ent_prod = ent_prod
        self.ent_buy = ent_buy
        self.ent_sell = ent_sell

        self._unsub = None
        self._listeners: list[callable] = []

        self._dirty = False
        self._last_save_monotonic = 0.0

    def add_listener(self, cb):
        self._listeners.append(cb)

    @callback
    def _notify(self):
        for cb in self._listeners:
            cb()

    def _get_inputs(self) -> tuple[float, float, float, float]:
        buy = _as_float(self.hass.states.get(self.ent_buy).state if self.hass.states.get(self.ent_buy) else None)
        sell = _as_float(self.hass.states.get(self.ent_sell).state if self.hass.states.get(self.ent_sell) else None)

        buy = buy if buy is not None else self.totals.last_buy
        sell = sell if sell is not None else self.totals.last_sell

        usage_w = 0.0
        prod_w = 0.0

        if self.mode == MODE_SIGNED:
            st = self.hass.states.get(self.ent_signed) if self.ent_signed else None
            val = _as_float(st.state if st else None)
            val = 0.0 if val is None else val

            if abs(val) < self.deadband_w:
                val = 0.0

            usage_w = max(val, 0.0)
            prod_w = max(-val, 0.0)

        else:
            st_u = self.hass.states.get(self.ent_usage) if self.ent_usage else None
            st_p = self.hass.states.get(self.ent_prod) if self.ent_prod else None
            u = _as_float(st_u.state if st_u else None)
            p = _as_float(st_p.state if st_p else None)
            usage_w = max(u if u is not None else 0.0, 0.0)
            prod_w = max(p if p is not None else 0.0, 0.0)

        return usage_w, prod_w, buy, sell

    def _maybe_roll_periods(self, now_local: datetime):
        for period in PERIODS:
            key = _period_key(now_local, period)
            if self.totals.keys.get(period) != key:
                self.totals.keys[period] = key
                self.totals.usage_kwh[period] = 0.0
                self.totals.prod_kwh[period] = 0.0
                self.totals.usage_cost[period] = 0.0
                self.totals.prod_profit[period] = 0.0

    async def async_start(self):
        # Initialize period keys if empty
        now = _now_local(self.hass)
        if not all(self.totals.keys.get(p) for p in PERIODS):
            for p in PERIODS:
                self.totals.keys[p] = _period_key(now, p)

        # Seed last known inputs
        usage_w, prod_w, buy, sell = self._get_inputs()
        self.totals.last_usage_w = usage_w
        self.totals.last_prod_w = prod_w
        self.totals.last_buy = buy
        self.totals.last_sell = sell

        # Seed timestamp
        if self.totals.last_ts is None:
            self.totals.last_ts = now.timestamp()

        entities_to_watch = {self.ent_buy, self.ent_sell}
        if self.mode == MODE_SIGNED and self.ent_signed:
            entities_to_watch.add(self.ent_signed)
        if self.mode == MODE_SPLIT:
            if self.ent_usage:
                entities_to_watch.add(self.ent_usage)
            if self.ent_prod:
                entities_to_watch.add(self.ent_prod)

        async def _handle(event):
            await self.async_process_update()

        self._unsub = async_track_state_change_event(self.hass, list(entities_to_watch), _handle)

        # Do one initial compute to align everything
        await self.async_process_update()

    async def async_process_update(self):
        now_local = _now_local(self.hass)
        now_ts = now_local.timestamp()

        last_ts = self.totals.last_ts
        if last_ts is None:
            self.totals.last_ts = now_ts
            return

        dt = now_ts - last_ts
        if dt <= 0:
            return

        # Roll periods first so the delta is attributed to the new period after boundary
        self._maybe_roll_periods(now_local)

        # Integrate using last known power and last known prices over dt
        usage_w = self.totals.last_usage_w
        prod_w = self.totals.last_prod_w
        buy = self.totals.last_buy
        sell = self.totals.last_sell

        usage_dkwh = (usage_w * dt) / 3_600_000.0
        prod_dkwh = (prod_w * dt) / 3_600_000.0

        for period in PERIODS:
            self.totals.usage_kwh[period] += usage_dkwh
            self.totals.prod_kwh[period] += prod_dkwh
            self.totals.usage_cost[period] += usage_dkwh * buy
            self.totals.prod_profit[period] += prod_dkwh * sell

        # Update “last” values based on current states
        cur_usage_w, cur_prod_w, cur_buy, cur_sell = self._get_inputs()
        self.totals.last_usage_w = cur_usage_w
        self.totals.last_prod_w = cur_prod_w
        self.totals.last_buy = cur_buy
        self.totals.last_sell = cur_sell
        self.totals.last_ts = now_ts

        self._dirty = True
        self._notify()

        # Save occasionally to reduce disk writes
        await self._maybe_save()

    async def _maybe_save(self):
        # Save every ~60 seconds if dirty, and also whenever boundaries roll (already dirty anyway)
        import time
        now = time.monotonic()
        if self._dirty and (now - self._last_save_monotonic) > 60:
            await self.async_save()
            self._last_save_monotonic = now

    async def async_save(self):
        data = {
            "usage_kwh": self.totals.usage_kwh,
            "prod_kwh": self.totals.prod_kwh,
            "usage_cost": self.totals.usage_cost,
            "prod_profit": self.totals.prod_profit,
            "last_ts": self.totals.last_ts,
            "last_usage_w": self.totals.last_usage_w,
            "last_prod_w": self.totals.last_prod_w,
            "last_buy": self.totals.last_buy,
            "last_sell": self.totals.last_sell,
            "keys": self.totals.keys,
        }
        await self.store.async_save(data)
        self._dirty = False


class BaseCalcSensor(RestoreEntity):
    should_poll = False

    def __init__(self, calc: EnergyProfitCalculator, prefix: str, period: str, kind: str):
        self.calc = calc
        self.prefix = prefix
        self.period = period
        self.kind = kind

        self._attr_has_entity_name = True
        self._attr_name = f"{prefix}_{period}_{kind}"
        self._attr_unique_id = f"{DOMAIN}_{calc.entry.entry_id}_{prefix}_{period}_{kind}"

        self._unsub = None

    async def async_added_to_hass(self):
        @callback
        def _changed():
            self.async_write_ha_state()

        self.calc.add_listener(_changed)

    @property
    def extra_state_attributes(self):
        t = self.calc.totals
        return {
            "period_key": t.keys.get(self.period, ""),
            "mode": self.calc.mode,
            "buy_price_last": t.last_buy,
            "sell_price_last": t.last_sell,
        }


class EnergySensor(BaseCalcSensor, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "kWh"

    @property
    def native_value(self):
        t = self.calc.totals
        if self.kind == "energy_usage":
            return round(t.usage_kwh[self.period], 6)
        if self.kind == "energy_production":
            return round(t.prod_kwh[self.period], 6)
        if self.kind == "energy_usage_minus_production":
            return round(t.usage_kwh[self.period] - t.prod_kwh[self.period], 6)
        return None


class MoneySensor(BaseCalcSensor, SensorEntity):
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL

    @property
    def native_unit_of_measurement(self):
        # Use HA configured currency if available
        cur = getattr(self.hass.config, "currency", None)
        return cur or "EUR"

    @property
    def native_value(self):
        t = self.calc.totals
        usage_cost = t.usage_cost[self.period]
        prod_profit = t.prod_profit[self.period]

        if self.kind == "energy_usage_cost":
            return round(usage_cost, 6)
        if self.kind == "energy_production_profit":
            return round(prod_profit, 6)
        if self.kind == "energy_production_cost_minus_profit":
            return round(usage_cost - prod_profit, 6)
        return None
