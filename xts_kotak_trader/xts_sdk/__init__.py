"""Vendored XTS Connect SDK (from the PCS MotilalDemoProject), lightly adapted:
config comes from .env instead of config.ini, and requests carry a timeout."""
from .Connect import XTSConnect
from . import Exception as exceptions

__all__ = ["XTSConnect", "exceptions"]
