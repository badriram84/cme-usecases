"""Read CSV/JSON sources, apply a mapping, validate against a template.

Plain Python + pandas. Works on a local folder or a Databricks /Volumes path.
`write_delta` is the only Spark touchpoint.
"""
import json
import re
from pathlib import Path

import pandas as pd
import yaml

from core.templates import Template, load_template, parse_series, null_mask, validate

_EXTS = {".csv", ".json", ".jsonl", ".ndjson"}


def _stringify(df: pd.DataFrame) -> pd.DataFrame:
    """All values -> str (or None) so mapping/casts own every conversion."""
    f = lambda v: None if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v)  # noqa: E731
    d = df.astype(object)
    return d.map(f) if hasattr(d, "map") else d.applymap(f)  # DataFrame.map needs pandas>=2.1


def _read_json(path: Path) -> pd.DataFrame:
    text = path.read_text(encoding="utf-8-sig")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:  # JSON lines
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list)]
        data = lists[0] if lists else [data]
    return pd.json_normalize(data)


def read_source(folder, pattern: str = "*") -> pd.DataFrame:
    """Concat every CSV/JSON file in `folder` matching glob `pattern`.
    All values are returned as strings; `_source_file` records lineage."""
    files = sorted(p for p in Path(folder).glob(pattern)
                   if p.is_file() and p.suffix.lower() in _EXTS)
    if not files:
        raise FileNotFoundError(f"no csv/json files match '{pattern}' in {folder}")
    frames = []
    for f in files:
        if f.suffix.lower() == ".csv":
            df = pd.read_csv(f, dtype=str, keep_default_na=False, na_values=[""],
                             encoding="utf-8-sig")
        else:
            df = _read_json(f)
        df = _stringify(df)
        df.columns = [str(c).strip() for c in df.columns]
        df["_source_file"] = f.name
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def load_mapping(path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def _strip_money(s: pd.Series) -> pd.Series:
    def clean(v):
        if v is None or (not isinstance(v, str) and pd.isna(v)):
            return v
        t = str(v).strip()
        neg = t.startswith("(") and t.endswith(")")
        c = re.sub(r"[^\d.\-]", "", t)
        if c in ("", "-", "."):
            return v  # leave for validation to reject
        return f"-{c.lstrip('-')}" if neg else c
    return s.map(clean)


def _parse_dates(s: pd.Series, formats) -> pd.Series:
    formats = [formats] if isinstance(formats, str) else list(formats)
    out = s.astype(object).copy()
    todo = ~null_mask(s)
    for fmt in formats:
        if not todo.any():
            break
        dt = pd.to_datetime(s[todo], format=fmt, errors="coerce")
        ok = dt.notna()
        has_time = any(t in fmt for t in ("%H", "%I", "%M", "%S"))
        out[ok[ok].index] = dt[ok].dt.strftime("%Y-%m-%d %H:%M:%S" if has_time else "%Y-%m-%d")
        todo = todo & ~out.index.isin(ok[ok].index)
    return out


def _norm_cast(s: pd.Series, type_: str) -> pd.Series:
    """Normalise to a canonical string form; values that fail are left unchanged."""
    parsed, bad = parse_series(s, type_)
    canon = parsed.map(lambda v: None if v is None or (not isinstance(v, (str, bool)) and pd.isna(v))
                       else (str(v).lower() if isinstance(v, bool) else str(v)))
    if type_ == "decimal":
        canon = canon.map(lambda v: v if v is None else repr(float(v)))
    out = s.astype(object).copy()
    ok = ~bad & ~null_mask(s)
    out[ok] = canon[ok]
    return out


def apply_mapping(df: pd.DataFrame, mapping: dict) -> pd.DataFrame:
    """Order: rename, defaults, strip_money, value_maps, date_formats, casts, drop_extra."""
    out = _stringify(df) if len(df) else df.copy()
    out.columns = [str(c).strip() for c in out.columns]
    columns = mapping.get("columns", {}) or {}
    out = out.rename(columns={str(k).strip(): v for k, v in columns.items()})

    for col, val in (mapping.get("defaults") or {}).items():
        if col not in out.columns:
            out[col] = None
        out[col] = out[col].astype(object).where(~null_mask(out[col]), str(val))

    for col in mapping.get("strip_money") or []:
        if col in out.columns:
            out[col] = _strip_money(out[col])

    for col, vmap in (mapping.get("value_maps") or {}).items():
        if col in out.columns:
            exact = {str(k): v for k, v in vmap.items()}
            lower = {k.lower(): v for k, v in exact.items()}
            out[col] = out[col].map(
                lambda v: v if v is None or pd.isna(v)
                else exact.get(str(v).strip(), lower.get(str(v).strip().lower(), v)))

    for col, fmts in (mapping.get("date_formats") or {}).items():
        if col in out.columns:
            out[col] = _parse_dates(out[col], fmts)

    for col, type_ in (mapping.get("casts") or {}).items():
        if col in out.columns:
            out[col] = _norm_cast(out[col], type_)

    if mapping.get("drop_extra"):
        keep = set(columns.values()) | set(mapping.get("defaults") or {})
        out = out[[c for c in out.columns if c in keep or c.startswith("_")]]
    return out


def ingest(folder, mapping_path, template_path, pattern: str | None = None):
    """read_source -> apply_mapping -> validate. Returns (clean_df, rejects_df)."""
    mapping = load_mapping(mapping_path)
    template: Template = load_template(template_path)
    target = mapping.get("target_template")
    if target and target != template.name:
        raise ValueError(f"mapping targets '{target}' but template is '{template.name}'")
    raw = read_source(folder, pattern or mapping.get("pattern", "*"))
    return validate(apply_mapping(raw, mapping), template)


def to_spark_df(spark, df: pd.DataFrame, schema=None):
    """pandas frame -> Spark DataFrame. `schema` is a DDL string (see templates.spark_ddl) -
    required when the frame is empty or a column is all-null."""
    pdf = df.astype(object).where(df.notna(), None)
    def py(v):  # Spark wants python datetimes, not pd.Timestamp
        return v.to_pydatetime() if isinstance(v, pd.Timestamp) else v
    rows = [tuple(py(v) for v in r) for r in pdf.itertuples(index=False, name=None)]
    return spark.createDataFrame(rows, schema=schema or list(pdf.columns))


def write_delta(spark, df: pd.DataFrame, table: str, mode: str = "overwrite", schema=None) -> int:
    """Write a pandas frame to a Delta table. `schema` is a DDL string (see
    templates.spark_ddl) - required when the frame is empty or a column is all-null."""
    sdf = to_spark_df(spark, df, schema)
    writer = sdf.write.format("delta").mode(mode)
    if mode == "overwrite":
        writer = writer.option("overwriteSchema", "true")
    writer.saveAsTable(table)
    return len(df)
