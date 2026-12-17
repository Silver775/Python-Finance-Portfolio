"""Allow running the package with ``python -m finledger``."""

from finledger.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
