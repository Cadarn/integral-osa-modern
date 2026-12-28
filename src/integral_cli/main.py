"""Backwards-compatibility entry point: `python -m integral_cli.main` runs the `integral` CLI."""

from integral.cli.main import app

__all__ = ["app"]

if __name__ == "__main__":
    app()
