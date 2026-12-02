"""Matplotlib real-time signal plotter and interactive control panel."""

from __future__ import annotations

from collections.abc import Callable

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from matplotlib.widgets import Button, Slider

from .can_worker import SimState
from .dbc_loader import DbcContext, SignalSpec
from .e2e_p11 import E2EP11Binding
from .physics import ThermalCoupling


class LiveCanPlotter:
    """動態建立即時波形子圖、互動滑桿與 Pause/Start 按鈕（自動隱藏 E2E 協定欄位避免版面擁擠）。"""

    def __init__(
        self,
        ctx: DbcContext,
        state: SimState,
        thermal: ThermalCoupling | None = None,
        e2e: E2EP11Binding | None = None,
        max_points: int = 200,
        on_close_callback: Callable[[], None] | None = None,
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._thermal = thermal
        self._e2e = e2e
        self._window_s = max(5.0, ctx.cycle_s * max_points)
        self._on_close_callback = on_close_callback

        # 保留 Widget 與 Animation 參考避免被 GC 回收
        self._sliders: list[Slider] = []
        self._btn_run: Button | None = None
        self._anim: FuncAnimation | None = None

    def _select_plot_specs(self) -> list[SignalSpec]:
        """排除由協定/物理模型自動推導的輔助欄位，保留主要物理訊號於圖表與滑桿。"""
        hidden: set[str] = set()
        if self._e2e is not None:
            hidden.update(self._e2e.signal_names)
        if self._thermal is not None:
            for auto_sig in ("enginestate", "coolingfanreq"):
                name = self._ctx.find_signal_name(auto_sig)
                if name:
                    hidden.add(name)
        filtered = [sp for sp in self._ctx.specs if sp.name not in hidden]
        return filtered if filtered else list(self._ctx.specs)

    def show(self) -> None:
        ctx = self._ctx
        state = self._state
        thermal = self._thermal
        specs = self._select_plot_specs()
        n_sigs = len(specs)

        panel_bottom = 0.03
        panel_top = min(0.42, 0.07 + 0.06 * n_sigs)
        fig_height = max(6.8, 2.3 * n_sigs + 2.4)

        fig, axes_2d = plt.subplots(
            n_sigs, 1, sharex=True, squeeze=False, figsize=(11, fig_height)
        )
        axes = [axes_2d[i, 0] for i in range(n_sigs)]
        fig.canvas.manager.set_window_title(
            f"AUTOSAR-open | {ctx.message.name} (0x{ctx.message.frame_id:03X}) "
            f"| {ctx.senders_str} -> {ctx.receivers_str}"
        )
        plt.subplots_adjust(
            left=0.11, right=0.96, top=0.91, bottom=panel_top + 0.09, hspace=0.25
        )

        # 建立各 Signal 子圖
        colors = plt.rcParams["axes.prop_cycle"].by_key()["color"]
        lines: dict[str, plt.Line2D] = {}
        for idx, (ax, sp) in enumerate(zip(axes, specs)):
            color = colors[idx % len(colors)]
            (line,) = ax.plot([], [], color=color, linewidth=2, label=sp.ylabel)
            lines[sp.name] = line
            pad = (sp.max_val - sp.min_val) * 0.05 or 1.0
            ax.set_ylabel(sp.ylabel)
            ax.set_ylim(sp.min_val - pad, sp.max_val + pad)
            if thermal is not None and sp.name == thermal.temp_signal:
                ax.axhline(
                    thermal.model.THERMOSTAT_OPEN_C,
                    color="#ff7f0e",
                    linestyle=":",
                    linewidth=1.2,
                    label=f"Thermostat Open ({thermal.model.THERMOSTAT_OPEN_C:.0f}C)",
                )
                ax.axhline(
                    thermal.model.FAN_ON_C,
                    color="#d62728",
                    linestyle="--",
                    linewidth=1.2,
                    label=f"Fan ON ({thermal.model.FAN_ON_C:.0f}C)",
                )
            ax.grid(True, linestyle="--", alpha=0.5)
            ax.legend(loc="upper right")
        axes[-1].set_xlabel("Simulation Time (s)")

        # 頂部即時 Trace 資訊條
        trace_banner = fig.text(
            0.5,
            0.955,
            state.latest_trace,
            ha="center",
            va="center",
            fontsize=9.0,
            family="monospace",
            bbox={"boxstyle": "round,pad=0.3", "facecolor": "#f0f4f8", "edgecolor": "#999"},
        )

        # 動態產生滑桿（右側預留數值顯示空間，不與按鈕重疊）
        panel_h = panel_top - panel_bottom
        slot_h = panel_h / max(n_sigs, 1)
        bar_h = min(0.032, slot_h * 0.60)
        for idx, sp in enumerate(specs):
            y_pos = panel_top - (idx + 1) * slot_h + (slot_h - bar_h) / 2
            ax_sl = fig.add_axes([0.17, y_pos, 0.50, bar_h])

            if thermal is not None and sp.name == thermal.temp_signal:
                slider = Slider(
                    ax_sl,
                    "AmbientTemp",
                    -20.0,
                    50.0,
                    valinit=state.ambient_temp,
                    valstep=1.0,
                )

                def _cb_amb(val: float) -> None:
                    with state.lock:
                        state.ambient_temp = float(val)

                slider.on_changed(_cb_amb)
            else:
                slider = Slider(
                    ax_sl,
                    sp.name,
                    sp.min_val,
                    sp.max_val,
                    valinit=state.targets[sp.name],
                    valstep=sp.step,
                )

                def make_cb(sig_name: str):
                    def _cb(val: float) -> None:
                        with state.lock:
                            state.targets[sig_name] = float(val)
                    return _cb

                slider.on_changed(make_cb(sp.name))
            self._sliders.append(slider)

        # Pause/Start 按鈕（獨立右側欄，垂直置中並對齊圖表右緣）
        btn_h = min(0.055, panel_h * 0.65)
        btn_y = panel_bottom + (panel_h - btn_h) / 2
        ax_btn_run = fig.add_axes([0.81, btn_y, 0.15, btn_h])
        btn_run = Button(ax_btn_run, "Pause Sim")
        self._btn_run = btn_run

        def on_toggle_run(_event) -> None:
            with state.lock:
                state.running = not state.running
                is_running = state.running
            btn_run.label.set_text("Pause Sim" if is_running else "Start Sim")

        btn_run.on_clicked(on_toggle_run)

        def update_plot(_frame_idx: int):
            with state.lock:
                t_list = list(state.times)
                snap = {sp.name: list(state.history[sp.name]) for sp in specs}
                banner_str = state.latest_trace

            if t_list:
                for sp in specs:
                    lines[sp.name].set_data(t_list, snap[sp.name])
                t_max = t_list[-1]
                t_min = max(0.0, t_max - self._window_s)
                axes[0].set_xlim(t_min, max(self._window_s, t_max + ctx.cycle_s * 4))
                trace_banner.set_text(banner_str)

            return [*lines.values(), trace_banner]

        def on_close(_event) -> None:
            if self._on_close_callback is not None:
                self._on_close_callback()

        fig.canvas.mpl_connect("close_event", on_close)
        self._anim = FuncAnimation(
            fig, update_plot, interval=50, blit=False, cache_frame_data=False
        )
        plt.show()
