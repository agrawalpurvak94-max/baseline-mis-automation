"""MIS-only phase registry (contract v1).

Mirrors the shape of the generic phase registry the shared Inventory Automation builder provides
(`phase_registry.py` in that project), but lists ONLY MIS's own phases. No Inventory phase is ever
registered here, and this module imports nothing from Inventory Automation.
"""
from __future__ import annotations

CONTRACT_VERSION = "1"
SERVICE_NAME = "medreich-mis-workbook-builder"

_BUILDERS: dict = {}
VALID_PHASES: tuple = ()


def register(phase, describe_fn):
    """Register one MIS phase's `describe()` callable under its phase name."""
    _BUILDERS[phase] = describe_fn
    global VALID_PHASES
    VALID_PHASES = tuple(_BUILDERS)


def describe(phase):
    """Full description of one phase, or KeyError for an unknown phase."""
    return _BUILDERS[phase]()


def describe_all():
    return {p: _BUILDERS[p]() for p in VALID_PHASES}
