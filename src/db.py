"""DuckDB connection, and a runner for the files in sql/."""

import datetime as dt

import duckdb
import pandas as pd

from src.config import PROJECT_ROOT, Config

SQL_FOLDER = PROJECT_ROOT / "sql"


class StopRule(RuntimeError):
    """The data breaks a rule the project depends on. The owner decides what happens next."""


def connect(cfg: Config) -> duckdb.DuckDBPyConnection:
    file = cfg.path("database")
    file.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(file))
    con.execute("SET memory_limit = ?", [cfg["duckdb"]["memory_limit"]])
    con.execute("SET threads = ?", [cfg["duckdb"]["threads"]])
    return con


def run_sql(con: duckdb.DuckDBPyConnection, name: str, variables: dict) -> None:
    """Run one SQL file. It reads the variables with getvariable('name')."""
    for key, value in variables.items():
        cast = "::DATE" if isinstance(value, dt.date) else ""
        con.execute(f"SET VARIABLE {key} = ?{cast}", [value])
    con.execute((SQL_FOLDER / name).read_text(encoding="utf-8"))


def write_reports(
    con: duckdb.DuckDBPyConnection, cfg: Config, reports: dict[str, str]
) -> dict[str, pd.DataFrame]:
    """Write each table to its file in reports/tables/. Return the tables by name."""
    tables = {name: con.execute(f"SELECT * FROM {name}").df() for name in reports}
    save_tables(cfg, {file: tables[name] for name, file in reports.items()})
    return tables


def save_tables(cfg: Config, tables: dict[str, pd.DataFrame]) -> None:
    """Write result tables to reports/tables/. Never pass one with a row per loan."""
    folder = cfg.path("reports") / "tables"
    folder.mkdir(parents=True, exist_ok=True)
    for file, table in tables.items():
        table.to_csv(folder / file, index=False, lineterminator="\n")
