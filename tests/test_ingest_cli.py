"""Protect the boundary between configuration errors and individual feed failures."""

from pathlib import Path

import pandas as pd
import pytest

from archer import cli
from archer.data import ingest
from archer.data.gates import GateResult
from archer.data.store import ParquetStore, StoreError
from archer.errors import IntegrityError, MissingDataError


def test_universe_can_come_from_config_or_an_explicit_override(tmp_path, monkeypatch):
    config = tmp_path / "data.yaml"
    config.write_text(
        Path("config/data.yaml").read_text() + "\n  universe: chosen.yaml\n"
    )
    seen = []

    def read(path):
        seen.append(path)
        raise MissingDataError("fixture")

    monkeypatch.setattr(ingest, "load_universe", read)
    args = ["ingest", "--config", str(config)]
    assert cli.main(args) == 2
    assert cli.main(args + ["--universe", "override.yaml"]) == 2
    assert seen == ["chosen.yaml", "override.yaml"]


def test_bad_yaml_and_missing_input_are_command_errors(tmp_path):
    config = tmp_path / "missing.yaml"
    args = ["ingest", "--config", str(config)]
    assert cli.main(args) == 2
    config.write_text("data: [")
    assert cli.main(args) == 2
    with pytest.raises(SystemExit) as error:
        cli.main(["ingest", "--symbols"])
    assert error.value.code == 2


@pytest.mark.parametrize(
    "status,code", [("ok", 0), ("flagged", 0), ("failed", 1), ("fetch_error", 1)]
)
def test_cli_reports_gate_detail_and_outcome(status, code, monkeypatch, capsys):
    gates = (
        ()
        if status == "fetch_error"
        else (GateResult("gate", "A", status, "quality", pd.Index([2])),)
    )
    report = ingest.SymbolReport("A", status, None, 1, gate_results=gates)
    monkeypatch.setattr(ingest, "run_from_config", lambda *args, **kwargs: [report])
    assert cli.main(["ingest"]) == code
    output = capsys.readouterr().out
    assert status in output
    if status in ("flagged", "failed"):
        assert "quality" in output and "bad_rows=1" in output


def test_empty_run_is_not_a_success(monkeypatch):
    monkeypatch.setattr(ingest, "run_from_config", lambda *args, **kwargs: [])
    assert cli.main(["ingest"]) == 1


def test_forecast_loader_normalizes_dates_and_checks_integrity(tmp_path):
    from test_data_doctrine import make_inst

    store = ParquetStore(tmp_path / "bronze", tmp_path / "silver")
    with pytest.raises(MissingDataError):
        store.load_prices(["TEST"])
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2025-01-03T20:00Z", "2025-01-02T18:00Z"]),
            "symbol": "TEST",
            "open": 10,
            "high": 11,
            "low": 8,
            "close": [10, 9],
            "adj_close": [10, 9],
            "volume": 1000,
        }
    )
    store.write_silver(frame, make_inst(), inputs=(), gate_summary="ok")
    expected = frame.copy()
    expected["date"] = (
        pd.to_datetime(frame["date"], utc=True).dt.tz_convert(None).dt.normalize()
    )
    pd.testing.assert_frame_equal(
        store.load_prices(["TEST"]), expected.sort_values("date").reset_index(drop=True)
    )
    assert store.load_prices(
        ["TEST"], start="2025-01-02", end="2025-01-03"
    ).close.tolist() == [9]
    store.silver_path("TEST").write_bytes(b"changed")
    with pytest.raises(IntegrityError) as failure:
        store.load_prices(["TEST"])
    assert isinstance(failure.value, StoreError)
