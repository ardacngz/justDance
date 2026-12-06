"""Combine main's shared schemas with this branch's source-package schemas."""
from pathlib import Path

_source_schemas = Path(__file__).resolve().parents[2] / "src" / "justdance" / "schemas"
if _source_schemas.is_dir() and str(_source_schemas) not in __path__:
    __path__.append(str(_source_schemas))
