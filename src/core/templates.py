"""Target templates (YAML) and validation of a DataFrame against them."""
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

TYPES = ("string", "int", "decimal", "date", "timestamp", "bool")
_TRUE = {"true", "t", "yes", "y", "1"}
_FALSE = {"false", "f", "no", "n", "0"}
_SPARK = {"string": "STRING", "int": "BIGINT", "decimal": "DOUBLE",
          "date": "DATE", "timestamp": "TIMESTAMP", "bool": "BOOLEAN"}


@dataclass
class Column:
    name: str
    type: str = "string"
    required: bool = False
    description: str = ""
    example: object = None
    allowed: list | None = None   # optional allowed values (string columns)
    precision: int | None = None  # decimal columns: target SQL precision
    scale: int | None = None      # decimal columns: target SQL scale


@dataclass
class Template:
    name: str
    columns: list[Column] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.columns]


def load_template(path) -> Template:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    cols = []
    for c in raw["columns"]:
        col = Column(**c)
        if col.type not in TYPES:
            raise ValueError(f"column {col.name}: unknown type '{col.type}' (allowed: {TYPES})")
        cols.append(col)
    return Template(name=raw["name"], columns=cols)


def spark_ddl(template: Template) -> str:
    """DDL schema string for spark.createDataFrame(..., schema=ddl)."""
    return ", ".join(f"`{c.name}` {_SPARK[c.type]}" for c in template.columns)


def to_datetime_iso(s: pd.Series) -> pd.Series:
    """Strict-ish ISO parse; serverless ships pandas 1.5.3 (no format="ISO8601")."""
    if int(pd.__version__.split(".")[0]) >= 2:
        return pd.to_datetime(s, format="ISO8601", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def null_mask(s: pd.Series) -> pd.Series:
    """True where value is missing or blank."""
    return s.isna() | (s.astype(str).str.strip() == "")


def parse_series(s: pd.Series, type_: str) -> tuple[pd.Series, pd.Series]:
    """Parse `s` as `type_`. Returns (parsed, bad) - bad is True where a non-null value failed."""
    null = null_mask(s)
    txt = s.astype(str).str.strip().where(~null, None).astype(object)
    live = txt[~null]
    if type_ == "string":
        return txt, pd.Series(False, index=s.index)
    if type_ in ("int", "decimal"):
        num = pd.to_numeric(live, errors="coerce")
        bad_live = num.isna()
        if type_ == "int":
            bad_live = bad_live | (num % 1 != 0)
        out = pd.Series(float("nan"), index=s.index, dtype="float64")
        out[live.index] = num.where(~bad_live)
        if type_ == "int":
            out = out.astype("Int64")
    elif type_ in ("date", "timestamp"):
        dt = to_datetime_iso(live)
        bad_live = dt.isna()
        if type_ == "date":
            vals = dt.dt.date.astype(object)
            out = pd.Series([None] * len(s), index=s.index, dtype=object)
            out[live.index] = vals.where(~bad_live, None)
        else:
            out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
            out[live.index] = dt
    elif type_ == "bool":
        low = live.str.lower()
        parsed = low.map(lambda v: True if v in _TRUE else (False if v in _FALSE else None))
        bad_live = parsed.isna()
        out = pd.Series([None] * len(s), index=s.index, dtype=object)
        out[live.index] = parsed
    else:
        raise ValueError(f"unknown type {type_}")
    bad = pd.Series(False, index=s.index)
    bad[live.index] = bad_live
    return out, bad


def validate(df: pd.DataFrame, template: Template) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (clean_df, rejects_df). Clean has exactly the template columns, typed.
    Rejects keep the original columns plus reject_reason."""
    df = df.reset_index(drop=True)
    if df.empty:     # a header-only file (a table with no rows this run) is valid: no rows, no rejects
        return (pd.DataFrame({c.name: pd.Series([], dtype=object) for c in template.columns}),
                df.assign(reject_reason=pd.Series([], dtype=object)))
    parsed = {}
    reasons = []
    for col in template.columns:
        if col.name not in df.columns:
            parsed[col.name] = pd.Series([None] * len(df), index=df.index, dtype=object)
            if col.required:
                reasons.append(pd.Series(f"{col.name}: column missing", index=df.index))
            continue
        s = df[col.name]
        parsed[col.name], bad = parse_series(s, col.type)
        if col.required:
            reasons.append(pd.Series(f"{col.name}: required value missing", index=df.index)
                           .where(null_mask(s), ""))
        raw = s.astype(str)
        if col.allowed:
            vals = parsed[col.name]
            outside = ~null_mask(s) & ~bad & ~vals.isin(col.allowed)
            reasons.append(("" + col.name + ": '" + raw + "' not in " + "|".join(map(str, col.allowed)))
                           .where(outside, ""))
        reasons.append(("" + col.name + ": invalid " + col.type + " '" + raw + "'").where(bad, ""))
    out = pd.DataFrame(parsed, index=df.index)
    if reasons:
        rdf = pd.concat(reasons, axis=1)
        reason = rdf.apply(lambda r: "; ".join(x for x in r if x), axis=1)
    else:
        reason = pd.Series("", index=df.index)
    reason = reason.astype(object)
    rejected = reason != ""
    clean = out[~rejected].reset_index(drop=True)
    rejects = df[rejected].copy()
    rejects["reject_reason"] = reason[rejected]
    return clean, rejects.reset_index(drop=True)
