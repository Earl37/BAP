from datetime import date, timedelta

import duckdb
import pandas as pd
import pytest

from src.data import expectations as gxs
from src.data.run_pipeline import run
from src.fairness.representation import area_parity, representation
from tests.conftest import RUN_DATE


def test_quality_improves_from_raw_to_published(finished):
    raw = finished.load_report("validation_intake.json")["cash_flows_quality"]
    final = finished.load_report("validation_curated.json")
    assert raw["warnings"] > 0 and final["critical_failures"] == 0


def test_gate_blocks_a_bad_table():
    df = pd.DataFrame({c: [1.0, 1.0] for c in gxs.MONEY} | {"location_id": ["BR001"] * 2, "business_date": pd.Timestamp("2026-01-01")})
    summary = gxs.run_suite(gxs.with_checks(df), gxs.cash_quality_suite(["BR001"], 0, "critical"), "t")
    with pytest.raises(gxs.ValidationFailed, match="unique"):
        gxs.require_pass(summary)


def test_run_stops_when_the_days_returns_have_not_arrived(finished, home):
    file = home / "data/processed/fact_cash_position_daily.parquet"
    before = file.read_bytes()
    with pytest.raises(gxs.ValidationFailed, match="max"):
        run(RUN_DATE + timedelta(days=1))
    assert file.read_bytes() == before      # the last good table stays in place


def test_warehouse_views_answer_and_segments_are_held(finished, home):
    with duckdb.connect(str(home / "data/processed/cat_warehouse.duckdb"), read_only=True) as db:
        sites = db.sql("SELECT COUNT(DISTINCT location_id) FROM vw_branch_dashboard").fetchall()[0][0]
        areas = db.sql("SELECT COUNT(DISTINCT area_type) FROM vw_compliance_fairness").fetchall()[0][0]
    assert (sites, areas) == (32, 3)
    assert finished.load_report("publication.json")["held_for_compliance"] == ["segment_cash_behaviour"]
    assert not (home / "data/processed/segment_cash_behaviour.parquet").exists()


def test_lineage_reaches_back_to_every_source(finished):
    parents = {s["output"]: s["inputs"] for s in finished.load_report("lineage.json")["steps"]}
    seen, todo = set(), ["fact_cash_position_daily"]
    while todo:
        name = todo.pop()
        seen.add(name)
        todo += [p for p in parents.get(name, []) if p not in seen]
    assert {"src_cash_flows", "src_mobile_money", "src_transactions", "src_customers", "calendar", "branches"} <= seen


def test_rerun_gives_the_same_table_and_deleted_personal_files_stay_deleted(finished, home):
    file = home / "data/processed/fact_cash_position_daily.parquet"
    first = pd.read_parquet(file).drop(columns="run_id")
    assert not (home / "data/raw/transactions/2026-01-01.csv").exists()     # past 90 days
    run(RUN_DATE)
    pd.testing.assert_frame_equal(first, pd.read_parquet(file).drop(columns="run_id"))
    assert not (home / "data/raw/transactions/2026-01-01.csv").exists()


def test_night_by_night_matches_one_big_load(finished, home):
    """Yesterday's table must not have used anything only known today."""
    file = home / "data/processed/fact_cash_position_daily.parquet"
    run(RUN_DATE)
    full = pd.read_parquet(file)
    run(RUN_DATE - timedelta(days=1))
    earlier = pd.read_parquet(file)
    assert earlier["business_date"].max() == pd.Timestamp(date(2026, 11, 29))
    keys = ["location_id", "business_date"]
    both = full.merge(earlier, on=keys, suffixes=("", "_earlier"))
    settled = both[(both["business_date"] < "2026-11-26") & both["repair"].ne("estimated")]
    for column in ("demand_mean_28", "digital_share_28d", "mobile_money_7d_ugx"):
        pd.testing.assert_series_equal(settled[column], settled[f"{column}_earlier"], check_names=False)
    run(RUN_DATE)


def test_representation_flags_the_missing_group():
    benchmark = {"shares": {"F": 0.5, "M": 0.5}, "source": "test"}
    skewed = representation(pd.Series(["F"] * 300 + ["M"] * 700), benchmark, 0.8, 0.01)
    fair = representation(pd.Series(["F"] * 495 + ["M"] * 505), benchmark, 0.8, 0.01)
    assert skewed["flagged"] and not fair["flagged"]
    assert skewed["groups"][0]["ratio"] == 0.6


def test_shortage_ratio_catches_what_the_availability_ratio_hides():
    fact = pd.DataFrame({"area_type": ["urban"] * 100 + ["rural"] * 100, "location_id": "x", "is_reported": True, "is_demand_adjusted": False,
                         "cash_out_flag": [1] + [0] * 99 + [1] * 6 + [0] * 94})
    flags = [c["flagged"] for c in area_parity(fact, 0.8, 1.25)["checks"]]
    assert flags == [False, False, True]
