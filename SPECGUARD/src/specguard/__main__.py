"""Allow running SpecGuard with ``python -m specguard``."""

from specguard.cli import cli

if __name__ == "__main__":
    cli(prog_name="specguard")
