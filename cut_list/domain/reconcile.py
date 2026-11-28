"""领域出口：新排布规则只保留在 layout.py。"""
from __future__ import annotations

from .layout import DomainError, run

__all__ = ["DomainError", "run"]
