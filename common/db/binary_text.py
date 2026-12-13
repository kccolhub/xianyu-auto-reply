"""Text comparisons that preserve case, trailing spaces and literal backslashes."""
from sqlalchemy import LargeBinary, cast, func
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


class BinaryText(FunctionElement):
    """Represent a text expression as bytes for exact comparison."""

    type = LargeBinary()
    inherit_cache = True


@compiles(BinaryText)
def _compile_binary_text(element, compiler, **kwargs):
    (column,) = element.clauses
    return compiler.process(cast(column, LargeBinary), **kwargs)


@compiles(BinaryText, "postgresql")
def _compile_postgresql_binary_text(element, compiler, **kwargs):
    (column,) = element.clauses
    return compiler.process(func.convert_to(column, "UTF8"), **kwargs)
