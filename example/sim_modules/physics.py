"""Physical plant models for automotive signal coupling."""

from __future__ import annotations

from dataclasses import dataclass

from .dbc_loader import DbcContext


class EngineThermalModel:
    """基於集中參數熱力學微分方程的引擎冷卻水溫物理模型。

    dT/dt = Q_gen(RPM) - Q_amb(T) - Q_rad(T) - Q_fan(T)
      - Q_gen(RPM): 燃燒產熱 + 摩擦損耗（含線性與二次項，RPM < 50 時為 0）
      - Q_amb(T)  : 牛頓冷卻定律自然散熱，k_amb * (T - T_amb)
      - Q_rad(T)  : 節溫器（水龜）於 82~92 degC 線性開啟，控制水箱大循環散熱
      - Q_fan(T)  : 電子冷卻風扇遲滯控制（>=96 degC 啟動、<=91 degC 關閉）
    """

    THERMOSTAT_OPEN_C = 82.0
    THERMOSTAT_FULL_C = 92.0
    FAN_ON_C = 96.0
    FAN_OFF_C = 91.0

    def __init__(
        self,
        rpm_max: float = 8000.0,
        init_temp: float = 70.0,
        ambient_temp: float = 25.0,
        t_min: float = -40.0,
        t_max: float = 215.0,
    ) -> None:
        self.rpm_max = max(1.0, rpm_max)
        self.temp = init_temp
        self.ambient_temp = ambient_temp
        self.t_min = t_min
        self.t_max = t_max
        self.thermostat_open = 0.0
        self.fan_on = False

    def step(self, rpm: float, dt: float, ambient_temp: float) -> float:
        self.ambient_temp = ambient_temp
        u = max(0.0, rpm) / self.rpm_max

        # 1. 引擎產熱率 (degC/s)
        q_gen = 0.0 if rpm < 50.0 else (1.6 + 6.5 * u + 14.0 * (u ** 2))

        # 2. 節溫器（水龜）開度：82~92 degC 線性開啟
        self.thermostat_open = max(
            0.0,
            min(
                1.0,
                (self.temp - self.THERMOSTAT_OPEN_C)
                / (self.THERMOSTAT_FULL_C - self.THERMOSTAT_OPEN_C),
            ),
        )

        # 3. 電子風扇遲滯控制（Hysteresis）
        if self.temp >= self.FAN_ON_C:
            self.fan_on = True
        elif self.temp <= self.FAN_OFF_C:
            self.fan_on = False

        # 4. 散熱率 (degC/s)
        delta_t = self.temp - self.ambient_temp
        k_amb = 0.035
        k_rad = 0.110 * self.thermostat_open
        k_fan = 0.085 if self.fan_on else 0.0
        q_cool = (k_amb + k_rad + k_fan) * delta_t

        # 5. 歐拉積分更新水溫並限制於 DBC 合法範圍
        self.temp += (q_gen - q_cool) * dt
        self.temp = max(self.t_min, min(self.t_max, self.temp))
        return self.temp

    def status_note(self) -> str:
        return (
            f" | T_amb={self.ambient_temp:.0f}C"
            f" | Therm={self.thermostat_open * 100:3.0f}%"
            f" | Fan={'ON' if self.fan_on else 'OFF'}"
        )


@dataclass
class ThermalCoupling:
    """封裝 EngineRPM -> CoolantTemp 的熱力學綁定資訊。"""

    rpm_signal: str
    temp_signal: str
    model: EngineThermalModel


def create_thermal_model_if_applicable(ctx: DbcContext) -> ThermalCoupling | None:
    """若 DBC 同時具備 EngineRPM 與 CoolantTemp，自動建立熱力學物理模型。"""
    rpm_sig = ctx.find_signal_name("enginerpm")
    temp_sig = ctx.find_signal_name("coolanttemp")
    if not (rpm_sig and temp_sig):
        return None

    spec_by_name = {sp.name: sp for sp in ctx.specs}
    rpm_sp = spec_by_name[rpm_sig]
    temp_sp = spec_by_name[temp_sig]
    model = EngineThermalModel(
        rpm_max=rpm_sp.max_val,
        init_temp=70.0,
        ambient_temp=25.0,
        t_min=temp_sp.min_val,
        t_max=temp_sp.max_val,
    )
    return ThermalCoupling(rpm_signal=rpm_sig, temp_signal=temp_sig, model=model)
