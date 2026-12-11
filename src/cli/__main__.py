"""Punto de entrada para ejecutar el CLI con `python -m src.cli`."""

from __future__ import annotations

import sys

from src.cli.main import run_cli

if __name__ == "__main__":
    sys.exit(run_cli())
