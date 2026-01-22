# Energy Profit Meter for Home Assistant

A custom Home Assistant integration that converts **power sensors** and **dynamic energy prices** into **daily, weekly, monthly, and yearly energy and money totals**.

It supports:
- Import and export energy
- Dynamic buy and sell prices (for example 15 minute pricing)
- Signed or split power sensors
- Correct integration across restarts
- Period based totals suitable for dashboards and analysis

---

## What this integration does

This integration listens to **power sensor updates** and **price updates** and continuously integrates:

- Energy usage (kWh)
- Energy production (kWh)
- Net energy (usage minus production)
- Energy cost (usage × buy price)
- Energy profit (production × sell price)
- Net cost (usage cost minus production profit)

For each of these, it creates:
- Daily totals
- Weekly totals (ISO weeks, Monday start)
- Monthly totals
- Yearly totals

All calculations are done internally. No `utility_meter`, `integration`, or template sensors are required.

---

## Supported input configurations

### Power sensor modes

You can choose **one of two modes** during setup.

---

### 1) Single signed power sensor

One sensor that reports power in **Watts (W)**:
- Positive value means energy usage (import)
- Negative value means energy production (export)

Example:
sensor.house_power


This is common for smart meters and inverter power sensors.

A small deadband is applied around zero (default 2 W) to avoid noise flipping between usage and production.

---

### 2) Split power sensors

Two separate sensors, both reporting **positive Watts (W)**:
- One represents energy usage
- One represents energy production

Example:
sensor.house_consumption_power
sensor.solar_production_power


Negative values are clamped to zero.

---

### Price sensors

Two price entities are required.

#### Buy price sensor
- Unit: currency per kWh (for example EUR/kWh)
- Updates whenever the energy buy price changes

Example:

sensor.energy_buy_price
#### Sell price sensor
- Unit: currency per kWh (for example EUR/kWh)
- Updates whenever the energy sell price changes

Example:
sensor.energy_sell_price


Prices may update at any interval. The integration correctly applies the price that was active during each integration interval.

---

## Created entities

During setup you choose a **prefix**, for example `house`.

The integration will create the following sensors.

### Energy usage
- `sensor.house_daily_energy_usage`
- `sensor.house_weekly_energy_usage`
- `sensor.house_monthly_energy_usage`
- `sensor.house_yearly_energy_usage`

### Energy production
- `sensor.house_daily_energy_production`
- `sensor.house_weekly_energy_production`
- `sensor.house_monthly_energy_production`
- `sensor.house_yearly_energy_production`

### Net energy (usage minus production)
- `sensor.house_daily_energy_usage_minus_production`
- `sensor.house_weekly_energy_usage_minus_production`
- `sensor.house_monthly_energy_usage_minus_production`
- `sensor.house_yearly_energy_usage_minus_production`

### Energy usage cost
- `sensor.house_daily_energy_usage_cost`
- `sensor.house_weekly_energy_usage_cost`
- `sensor.house_monthly_energy_usage_cost`
- `sensor.house_yearly_energy_usage_cost`

### Energy production profit
- `sensor.house_daily_energy_production_profit`
- `sensor.house_weekly_energy_production_profit`
- `sensor.house_monthly_energy_production_profit`
- `sensor.house_yearly_energy_production_profit`

### Net cost (usage cost minus production profit)
- `sensor.house_daily_energy_production_cost_minus_profit`
- `sensor.house_weekly_energy_production_cost_minus_profit`
- `sensor.house_monthly_energy_production_cost_minus_profit`
- `sensor.house_yearly_energy_production_cost_minus_profit`

---

## How calculations work

- Power values are integrated over time using the time delta between sensor updates
- Energy is calculated in kWh from power in Watts
- Costs and profits are calculated using the buy or sell price that was active during that time interval
- Period totals reset automatically at:
  - Daily: 00:00 local time
  - Weekly: Monday 00:00 local time (ISO week)
  - Monthly: first day of month
  - Yearly: January 1st

---

## Behavior in edge cases

### Home Assistant restart
- All totals are persisted to disk
- Integration resumes from the last saved timestamp
- At most a small amount of data (seconds) may be lost if Home Assistant stops unexpectedly

### Power sensor unavailable
- Power is treated as 0 W while unavailable
- Energy integration pauses for that sensor
- No guessing or backfilling is performed

### Price sensor unavailable
- Energy (kWh) continues to integrate normally
- Cost and profit integration pauses until a valid price is available again
- This prevents incorrect monetary totals

---

## Installation

1. Copy the `energy_profit_meter` folder into:
config/custom_components/
2. Restart Home Assistant

3. Go to:
Settings → Devices & Services → Add Integration → Energy Profit Meter

4. Select:
- Power sensor mode
- Power sensor(s)
- Buy price sensor
- Sell price sensor
- Prefix name

---

## Intended use cases

- Tracking household energy usage and production
- Calculating real energy costs with dynamic pricing
- Profit tracking for solar export
- Accurate long term energy and money statistics
- Advanced dashboards and analysis

---

## Development notes

- Event driven design, no polling
- Designed for correctness over guessing
- Internal persistence using Home Assistant storage
- Period based sensors use `state_class: total` and reset correctly


--- 

Note was mainly for my personal use, if someone wants to use it feel welcome but do not expect major support at this time. 
