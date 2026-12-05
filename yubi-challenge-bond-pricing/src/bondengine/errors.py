"""Typed errors. Every rejection of bad input raises a subclass of EngineError."""


class EngineError(ValueError):
    """Base class: the engine refuses to produce a number it cannot defend."""


class TermSheetError(EngineError):
    """The instrument definition is invalid or unsupported."""


class MarketDataError(EngineError):
    """Curve, calendar, demand or order-book input is invalid."""


class SolverError(EngineError):
    """No solution exists inside the supported search bounds."""
