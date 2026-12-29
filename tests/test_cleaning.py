import numpy as np
import pandas as pd
import pytest

from src.data import clean, generate_sample
from src.data.clean import MONEY, parse_dates, repair_row, usual_level

GOOD = {"opening_balance_ugx": 100e6, "withdrawals_ugx": 60e6, "deposits_ugx": 40e6, "replenishment_ugx": 20e6, "closing_balance_ugx": 100e6}
USUAL = {"withdrawals_ugx": 58e6, "deposits_ugx": 41e6}


def test_dates_day_first_is_not_confused_with_month_first():
    out = parse_dates(pd.Series(["2026-04-03", "03/04/2026", "soon"]))
    assert out[0] == out[1] == pd.Timestamp(2026, 4, 3) and pd.isna(out[2])


@pytest.mark.parametrize("column", MONEY)
def test_one_missing_figure_is_recovered_exactly(column):
    row, how = repair_row(pd.Series(GOOD | {column: np.nan})[MONEY], USUAL, 1000)
    assert row[column] == GOOD[column] and how == "filled_from_balance"


@pytest.mark.parametrize("wrong", [60e3, -60e6])
def test_unit_and_sign_errors_are_corrected(wrong):
    row, how = repair_row(pd.Series(GOOD | {"withdrawals_ugx": wrong})[MONEY], USUAL, 1000)
    assert row["withdrawals_ugx"] == 60e6 and row["deposits_ugx"] == 40e6 and how == "corrected_from_balance"


def test_correct_row_is_left_alone_even_if_unusual():
    row, how = repair_row(pd.Series(GOOD)[MONEY], {"withdrawals_ugx": 1e6, "deposits_ugx": 1e6}, 1000)
    assert how == "none" and row.to_dict() == GOOD


def test_usual_level_uses_the_past_only():
    days = pd.date_range("2026-01-05", periods=40)
    df = pd.DataFrame({"location_id": "X", "business_date": days, "v": 10.0})
    before = usual_level(df, "v", 8)
    df.loc[39, "v"] = 9999
    pd.testing.assert_series_equal(before, usual_level(df, "v", 8))


def test_missing_figure_and_wrong_sign_in_the_same_row():
    row, _ = repair_row(pd.Series(GOOD | {"withdrawals_ugx": -60e6, "closing_balance_ugx": np.nan})[MONEY], USUAL, 1000)
    assert row["withdrawals_ugx"] == 60e6 and row["closing_balance_ugx"] == 100e6


@pytest.mark.parametrize("seed", [11, 12, 13, 14])
def test_repairs_match_the_truth_the_faults_were_planted_in(home, seed):
    """The synthetic truth is known, so accuracy of the repairs can be measured."""
    rng = np.random.default_rng(seed)
    branches = pd.read_csv(home / "config/reference/branches.csv")
    events = pd.read_csv(home / "config/reference/calendar_uganda_2026.csv", parse_dates=["start_date", "end_date"])
    days = pd.date_range("2026-01-01", "2026-11-30")
    truth = generate_sample.simulate_cash(branches, generate_sample.day_flags(days, events), rng)
    faulty = generate_sample.add_faults(truth, branches, rng).drop(columns="arrival")
    calendar = clean.clean_calendar(events.astype({"start_date": str, "end_date": str}), days[0], days[-1], 25, 2)
    out, _, _ = clean.clean_cash_flows(faulty, clean.location_table(branches), calendar, days[-1], 1000, 8)
    both = out.merge(truth, on=["location_id", "business_date"], suffixes=("", "_true"))
    repaired = both[both["repair"].isin(["filled_from_balance", "corrected_from_balance"])]
    exact = np.isclose(repaired[MONEY], repaired[[f"{c}_true" for c in MONEY]], atol=1000).all(axis=1).mean()
    print(f"\nrepaired rows: {len(repaired)}, exact: {exact:.4f}")
    balance = out["opening_balance_ugx"] + out["deposits_ugx"] + out["replenishment_ugx"] - out["withdrawals_ugx"]
    assert (out[MONEY] >= 0).all().all() and ((balance - out["closing_balance_ugx"]).abs() <= 1000).all()
    assert len(repaired) > 100 and exact > 0.98
    assert len(both) == len(truth) == len(out)        # every true location-day is present, none invented
