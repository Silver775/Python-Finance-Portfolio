"""SpecGuard: detect breaking changes between two OpenAPI 3.x specifications."""

from specguard.diff import compare_specs
from specguard.errors import SpecError
from specguard.loader import load_spec, load_spec_text
from specguard.models import Change, DiffReport, Severity

__version__ = "1.0.0"

__all__ = [
    "Change",
    "DiffReport",
    "Severity",
    "SpecError",
    "__version__",
    "compare_specs",
    "load_spec",
    "load_spec_text",
]
