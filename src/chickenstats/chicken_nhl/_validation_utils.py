"""Utility functions used by the validation schemas.

Includes:
    * _get_base_type_and_nullable
    * _pandera_module
    * pydantic_to_pandera
    * convert_pydantic_models
    * build_pandera_schema
    * prepare_for_validation
    * coerce_to_schema
    * validate_dataframe
    * pydantic_to_native_polars
"""

from __future__ import annotations

import typing
import types
import pandera.errors
import pandera.polars as pa_pl

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandera.pandas as pa_pd
from pydantic import BaseModel
import polars as pl

from chickenstats.exceptions import SchemaValidationError, UnsupportedBackendError


def _get_base_type_and_nullable(annotation: typing.Any) -> tuple[typing.Any, bool]:
    """Extract the concrete base type and nullability flag from a Pydantic field annotation.

    Parameters:
        annotation (typing.Any):
            A Pydantic field annotation, as returned by ``model.model_fields[name].annotation``.

    Returns:
        tuple[type, bool]:
            ``(base_type, is_nullable)`` where ``base_type`` is a plain Python type (e.g.
            ``int``, ``str``) and ``is_nullable`` is ``True`` when the original annotation
            included ``None`` as a valid value.
    """
    is_nullable = False
    base_type = annotation

    # Pure string annotations
    if isinstance(annotation, str):
        if annotation.startswith(("list[", "List[")):
            inner_str = annotation.split("[")[1].split("]")[0].strip()
            if "int" in inner_str:
                return int, False
            elif "float" in inner_str:
                return float, False
            elif "bool" in inner_str:
                return bool, False
            else:
                return str, False
        elif annotation in ("list", "List"):
            return str, False  # Fallback for pure string lists

    origin = typing.get_origin(base_type)
    args = typing.get_args(base_type)

    # Check for Optional/Union types (e.g., list[int] | None)
    is_union = origin is typing.Union or origin is types.UnionType

    if is_union:
        if type(None) in args:
            is_nullable = True
            non_none_args = [a for a in args if a is not type(None)]
            if non_none_args:
                # Prefer concrete non-list types over bare `list` for unions like `list | int | None`
                non_list_args = [a for a in non_none_args if a is not list and typing.get_origin(a) is not list]
                base_type = non_list_args[0] if non_list_args else non_none_args[0]
                origin = typing.get_origin(base_type)
                args = typing.get_args(base_type)

    # Flatten lists to their inner types
    if origin is list or base_type is list:
        if args:
            base_type = args[0]  # Extract the inner type from `list[type]`
        else:
            base_type = str  # Fallback to string if it's just `list`

    return base_type, is_nullable


def _pandera_module(engine: str) -> types.ModuleType:
    """Return the pandera module that builds schemas for *engine*.

    Parameters:
        engine (str):
            Backend to build for — ``"polars"`` or ``"pandas"``.

    Returns:
        types.ModuleType:
            ``pandera.polars`` or ``pandera.pandas``, both of which expose ``Column`` and
            ``DataFrameSchema``.
    """
    if engine not in ("pandas", "polars"):
        raise UnsupportedBackendError("Engine must be 'pandas' or 'polars'")

    if engine == "polars":
        return pa_pl

    # pandas is optional, so import it here
    try:
        import pandera.pandas as pa_pd
    except ImportError as exc:
        raise ImportError(
            "pandas is required for pandas schema validation. Install with: pip install chickenstats[pandas]"
        ) from exc
    return pa_pd


@typing.overload
def pydantic_to_pandera(
    model: type[BaseModel], dtype_map: dict, pandera_options: dict, engine: typing.Literal["polars"]
) -> pa_pl.DataFrameSchema: ...


@typing.overload
def pydantic_to_pandera(
    model: type[BaseModel], dtype_map: dict, pandera_options: dict, engine: typing.Literal["pandas"]
) -> pa_pd.DataFrameSchema: ...


def pydantic_to_pandera(
    model: type[BaseModel], dtype_map: dict, pandera_options: dict, engine: typing.Literal["polars", "pandas"]
) -> pa_pd.DataFrameSchema | pa_pl.DataFrameSchema:
    """Convert a Pydantic v2 model to a pandera DataFrameSchema.

    Parameters:
        model (type[BaseModel]):
            The Pydantic model whose fields define the schema columns.
        dtype_map (dict):
            Mapping from a plain Python type (e.g. ``int``, ``str``) to the
            corresponding pandera dtype for the chosen engine.
        pandera_options (dict):
            Keyword arguments forwarded to the ``DataFrameSchema`` constructor
            (e.g. ``{"coerce": True, "ordered": True}``).
        engine (str):
            Backend to build for — ``"polars"`` or ``"pandas"``.

    Returns:
        pa_pd.DataFrameSchema | pa_pl.DataFrameSchema:
            A pandera schema ready to validate DataFrames of the given engine type.
    """
    pa = _pandera_module(engine)

    columns = {}

    for field_name, field_info in model.model_fields.items():
        base_type, is_nullable = _get_base_type_and_nullable(field_info.annotation)
        pandera_dtype = dtype_map.get(base_type, base_type)
        columns[field_name] = pa.Column(pandera_dtype, nullable=is_nullable)

    return pa.DataFrameSchema(columns, **pandera_options)


# Wrapper to convert multiple pydantic models at once
def convert_pydantic_models(pydantic_models: typing.Sequence[type[BaseModel]], dtype_map: dict) -> tuple:
    """Convert a sequence of Pydantic v2 models to native Polars schema dicts.

    Parameters:
        pydantic_models (Sequence[type[BaseModel]]):
            Pydantic models to convert, in the desired unpack order.
        dtype_map (dict):
            Mapping from plain Python types to ``pl.DataType`` instances
            (e.g. ``{int: pl.Int64, str: pl.String}``).

    Returns:
        tuple[dict[str, pl.DataType], ...]:
            One native Polars schema dict per input model, in input order.
    """
    polars_schemas = []

    for pydantic_model in pydantic_models:
        polars_schemas.append(pydantic_to_native_polars(pydantic_model, dtype_map))

    return tuple(polars_schemas)


@typing.overload
def build_pandera_schema(
    schema_dict: dict, *, dtype_map: dict, pandera_options: dict, engine: typing.Literal["polars"]
) -> pa_pl.DataFrameSchema: ...


@typing.overload
def build_pandera_schema(
    schema_dict: dict, *, dtype_map: dict, pandera_options: dict, engine: typing.Literal["pandas"]
) -> pa_pd.DataFrameSchema: ...


def build_pandera_schema(
    schema_dict: dict, *, dtype_map: dict, pandera_options: dict, engine: typing.Literal["polars", "pandas"]
) -> pa_pl.DataFrameSchema | pa_pd.DataFrameSchema:
    """Builds a pandera DataFrameSchema from a schema dictionary.

    Parameters:
        schema_dict (dict):
            A dictionary of column names and column options (e.g., nullable, default) to build the pandera DataFrameSchema.
        dtype_map (dict):
            A mapping of base datatypes to pandera datatypes.
        pandera_options (dict):
            A dictionary of options to build the pandera DataFrameSchema.
        engine (str):
            The backend engine to build the pandera DataFrameSchema. Either 'polars' or 'pandas'
    """
    pa = _pandera_module(engine)

    columns = {}

    for column_name, column_schema in schema_dict.items():
        base_dtype = column_schema["dtype"]
        pandera_dtype = dtype_map.get(base_dtype, base_dtype)

        is_nullable = column_schema["nullable"]
        is_required = column_schema["required"]
        default_value = column_schema["default"]

        column_kwargs: dict = {"nullable": is_nullable, "required": is_required}

        # False is the sentinel for "no default"; 0 and other falsy values are real defaults.
        if default_value is not False:
            column_kwargs["default"] = default_value

        columns[column_name] = pa.Column(pandera_dtype, **column_kwargs)

    return pa.DataFrameSchema(columns, **pandera_options)


def prepare_for_validation(df: pl.DataFrame, schema: pa_pl.DataFrameSchema) -> pl.DataFrame:
    """Select schema columns, then fill any missing required columns with their defaults.

    Selects df down to schema columns in schema order, then adds any required columns
    still absent using their schema defaults (optional columns are left absent). A
    second select after filling restores schema column order when new columns are added.
    """
    # Read the schemas once
    df_schema = df.schema
    columns = schema.columns

    # Keep schema column order and turn NaN into null where Int64 is expected
    selected = []
    missing = []
    for col_name, col_obj in columns.items():
        dtype = df_schema.get(col_name)
        if dtype is None:
            if col_obj.required:
                missing.append((col_name, col_obj))
        elif dtype == pl.Float64 and col_obj.dtype.type == pl.Int64:  # type: ignore[union-attr]
            selected.append(pl.col(col_name).fill_nan(None))
        else:
            selected.append(pl.col(col_name))
    df = df.select(selected)

    exprs = []
    for col_name, col_obj in missing:
        default = col_obj.default
        if default is not None:
            exprs.append(pl.lit(default).alias(col_name))
        elif col_obj.nullable:
            exprs.append(pl.lit(None, dtype=col_obj.dtype.type).alias(col_name))  # type: ignore[union-attr]
    if exprs:
        df = df.with_columns(exprs)
        filled = set(df.columns)
        df = df.select([c for c in columns if c in filled])

    return df


def _coerce_if_valid(df: pl.DataFrame, schema: pa_pl.DataFrameSchema) -> pl.DataFrame | None:
    """Do what pandera would for a schema of types and nullability, with Polars alone.

    Pandera takes most of an aggregation's time on a frame that is fine. Returns ``None``
    whenever anything looks wrong, so pandera decides and raises its own error.
    """
    columns = schema.columns
    if schema.checks or any(column.checks or column.unique for column in columns.values()):
        return None
    if any(column.required and name not in df.columns for name, column in columns.items()):
        return None

    try:
        coerced = df.cast({name: columns[name].dtype.type for name in df.columns})  # type: ignore[union-attr]
    except pl.exceptions.PolarsError:
        return None

    required = [name for name in coerced.columns if not columns[name].nullable]
    floats = [name for name in required if coerced.schema[name].is_float()]
    has_gaps = pl.any_horizontal(
        *[pl.col(name).null_count() > 0 for name in required],
        *[pl.col(name).is_nan().any() for name in floats],
        pl.lit(False),
    )
    return None if coerced.select(has_gaps).item() else coerced


def _parse_date_text(df: pl.DataFrame, schema: pa_pl.DataFrameSchema) -> pl.DataFrame:
    """Parse the "YYYY-MM-DD" text of each column the schema holds as a date; polars won't cast text to a date."""
    columns = schema.columns
    text = [
        name
        for name, dtype in df.schema.items()
        if dtype == pl.String and name in columns and columns[name].dtype.type == pl.Date  # type: ignore[union-attr]
    ]
    return df.with_columns(pl.col(text).str.to_date("%Y-%m-%d")) if text else df


def coerce_to_schema(df: pl.DataFrame, schema: pa_pl.DataFrameSchema) -> pl.DataFrame:
    """Coerce a frame to a pandera schema, leaving any frame that looks wrong to pandera.

    Unlike ``validate_dataframe``, nothing is selected or filled first, so a missing
    required column raises the error ``schema.validate`` would.

    Parameters:
        df (pl.DataFrame):
            The DataFrame to validate.
        schema (pa_pl.DataFrameSchema):
            The pandera Polars schema to validate against.

    Returns:
        pl.DataFrame:
            The validated (and coerced) DataFrame.

    Raises:
        SchemaValidationError: If the frame fails the schema.
    """
    df = _parse_date_text(df, schema)
    valid = _coerce_if_valid(df, schema)
    if valid is not None:
        return valid
    try:
        return schema.validate(df)
    except pandera.errors.SchemaError as exc:
        raise SchemaValidationError._from_pandera(exc) from exc


def validate_dataframe(df: pl.DataFrame, schema: pa_pl.DataFrameSchema) -> pl.DataFrame:
    """Prepare and validate a Polars DataFrame against a pandera schema.

    Parameters:
        df (pl.DataFrame):
            The raw DataFrame to validate.
        schema (pa_pl.DataFrameSchema):
            The pandera Polars schema to validate against.

    Returns:
        pl.DataFrame:
            The validated (and coerced) DataFrame.

    Raises:
        SchemaValidationError: If the frame fails the schema.
    """
    return coerce_to_schema(prepare_for_validation(df, schema), schema)


def frame_from_rows(rows: typing.Sequence[dict], schema: typing.Mapping[str, typing.Any]) -> pl.DataFrame:
    """Build a frame from row dicts, parsing the "YYYY-MM-DD" text of each date column.

    The NHL sends dates as text, and polars won't build a date column from it directly.
    """
    dates = [name for name, dtype in schema.items() if dtype == pl.Date]
    if not rows:
        return pl.DataFrame(schema=dict(schema))
    if not dates:
        return pl.from_dicts(rows, schema=dict(schema))

    as_text = {name: pl.String if name in dates else dtype for name, dtype in schema.items()}
    return pl.from_dicts(rows, schema=as_text).with_columns(pl.col(dates).str.to_date("%Y-%m-%d"))


def pydantic_to_native_polars(model: type[BaseModel], dtype_map: dict) -> dict[str, pl.DataType]:
    """Convert a Pydantic v2 model to a native Polars schema dict.

    Parameters:
        model (type[BaseModel]):
            The Pydantic model whose fields define the schema columns.
        dtype_map (dict):
            Mapping from plain Python types to ``pl.DataType`` instances
            (e.g. ``{int: pl.Int64, str: pl.String}``). Unmapped types fall back to
            ``pl.String``.

    Returns:
        dict[str, pl.DataType]:
            Column-name → Polars dtype mapping ready for ``pl.from_dicts(..., schema=...)``.
    """
    polars_schema = {}

    for field_name, field_info in model.model_fields.items():
        base_type, _ = _get_base_type_and_nullable(field_info.annotation)
        polars_schema[field_name] = dtype_map.get(base_type, pl.String)

    return polars_schema
