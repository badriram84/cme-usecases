from uc1_ad_revenue.jobs.build import band_params, sql_files
from core.sqlrun import load_statements


def test_daypart_windows_and_flight_flag_in_config():
    p = band_params()
    assert p["flight_whole_months"] == "false"
    assert "('prime', 20, 23)" in p["daypart_windows_values"]


def test_new_sql_renders_with_every_placeholder():
    values = {"catalog": "c", "schema": "s", "as_of_date": "latest", **band_params()}
    for f in sql_files():
        for stmt in load_statements(f, values):
            assert "${" not in stmt, f.name
