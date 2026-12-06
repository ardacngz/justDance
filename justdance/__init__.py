"""Repository CLI package, extended with the implementation under src/justdance."""
from pathlib import Path

_source_package = Path(__file__).resolve().parents[1] / "src" / "justdance"
if _source_package.is_dir() and str(_source_package) not in __path__:
    __path__.append(str(_source_package))
