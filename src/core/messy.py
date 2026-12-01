"""Turn a clean DataFrame into realistic messy export files, driven by a recipe YAML.

Recipe keys (all optional):
  rename: {std_col: messy_col}
  date_format_out: strftime format applied to date columns (auto-detected, or `date_columns`)
  money_as_string: [cols] or {columns: [...], format: "${:,.2f}"}
  format_columns: {std_col: "format string"} - per-column formats, e.g. {units: "{:,.0f}", pct: "{:.2f}%"}
  value_maps_out: {std_col: {std_value: messy_value}} - recode coded values (applied before rename)
  extra_columns: {name: constant}
  split_by: std column - one file per distinct value
  file_prefix, format (csv|json)
"""
import re
from pathlib import Path

import pandas as pd
import yaml


def load_recipe(path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def _is_date_col(s: pd.Series) -> bool:
    if pd.api.types.is_datetime64_any_dtype(s):
        return True
    vals = s.dropna()
    import datetime as dt
    return len(vals) > 0 and all(isinstance(v, (dt.date, dt.datetime)) for v in vals)


def _transform(df: pd.DataFrame, recipe: dict) -> pd.DataFrame:
    out = df.copy()
    fmt = recipe.get("date_format_out")
    if fmt:
        cols = recipe.get("date_columns") or [c for c in out.columns if _is_date_col(out[c])]
        for c in cols:
            out[c] = pd.to_datetime(out[c]).dt.strftime(fmt)
    ms = recipe.get("money_as_string")
    if ms:
        cols, mfmt = (ms, "${:,.2f}") if isinstance(ms, list) else (ms["columns"], ms.get("format", "${:,.2f}"))
        for c in cols:
            out[c] = out[c].map(lambda v: "" if pd.isna(v) else mfmt.format(v))
    for c, f in (recipe.get("format_columns") or {}).items():
        out[c] = out[c].map(lambda v, f=f: "" if pd.isna(v) else f.format(v))
    for c, vmap in (recipe.get("value_maps_out") or {}).items():
        out[c] = out[c].map(lambda v, vmap=vmap: vmap.get(v, v))
    out = out.rename(columns=recipe.get("rename") or {})
    for name, value in (recipe.get("extra_columns") or {}).items():
        out[name] = value
    return out


def _slug(v) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", str(v)).strip("-").lower() or "x"


def make_messy(df: pd.DataFrame, recipe: dict) -> list[tuple[str, pd.DataFrame]]:
    """Return [(filename, frame)]. Frames hold the messy values; use write_files to save."""
    prefix = recipe.get("file_prefix", "export")
    ext = recipe.get("format", "csv")
    split = recipe.get("split_by")
    if not split:
        return [(f"{prefix}.{ext}", _transform(df, recipe))]
    return [(f"{prefix}_{_slug(val)}.{ext}", _transform(g, recipe).reset_index(drop=True))
            for val, g in df.groupby(split, sort=True)]


def write_files(files, folder) -> list[Path]:
    """Write make_messy output to `folder` (csv or json by extension)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, df in files:
        p = folder / name
        if p.suffix == ".json":
            df.to_json(p, orient="records", indent=2)
        else:
            df.to_csv(p, index=False)
        paths.append(p)
    return paths
