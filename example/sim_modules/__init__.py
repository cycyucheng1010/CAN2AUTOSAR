"""Modular components for DBC-driven live CAN simulation."""

from .can_worker import CanSimWorker, SimState
from .dbc_loader import DbcContext, SignalSpec, load_dbc_context, resolve_default_dbc
from .e2e_p11 import E2EP11Binding, detect_e2e_p11_binding
from .logger import CanDataLogger
from .physics import EngineThermalModel, create_thermal_model_if_applicable
from .ui_plotter import LiveCanPlotter

__all__ = [
    "CanDataLogger",
    "CanSimWorker",
    "DbcContext",
    "E2EP11Binding",
    "EngineThermalModel",
    "LiveCanPlotter",
    "SignalSpec",
    "SimState",
    "create_thermal_model_if_applicable",
    "detect_e2e_p11_binding",
    "load_dbc_context",
    "resolve_default_dbc",
]
