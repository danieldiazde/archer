"""Small, restartable HAR schedule for one validated daily input series."""

import hashlib
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

from ..journal import load_object
from .dataset import (
    DEFAULT_HORIZON,
    DEFAULT_MONTHLY_WINDOW,
    DEFAULT_WEEKLY_WINDOW,
    add_vol_targets,
    build_har_inputs,
)
from .har import HARForecaster


def scheduled_har_forecast(
    *,
    variance: pd.Series,
    returns: pd.Series,
    as_of: pd.Timestamp | str,
    first_cutoff: pd.Timestamp | str,
    state_dir: Path,
    refit_every: int = 21,
    horizon: int = DEFAULT_HORIZON,
    weekly_window: int = DEFAULT_WEEKLY_WINDOW,
    monthly_window: int = DEFAULT_MONTHLY_WINDOW,
) -> pd.Series:
    """Forecast at one close, fitting once per block of observed sessions.

    Supply the complete validated history and a dedicated directory per series
    and experiment. Dates are counted from first_cutoff, never from process
    startup. A missing checkpoint is rebuilt at its original historical cutoff.
    Call once per completed session. For the original daily S&P 500 experiment:

        forecast = scheduled_har_forecast(
            variance=variance, returns=returns, as_of=session,
            first_cutoff="2013-12-31", state_dir=Path("data/state/spx-har"),
        )

    The returned series has one value in daily variance units. The caller
    must validate session coverage and point-in-time data before calling.
    """
    origin, anchor = pd.Timestamp(as_of), pd.Timestamp(first_cutoff)
    if not origin > anchor:
        raise ValueError("as_of must follow first_cutoff.")
    if not isinstance(refit_every, int) or refit_every < 1:
        raise ValueError("refit_every must be a positive integer.")

    inputs = build_har_inputs(
        variance=variance,
        returns=returns,
        as_of=origin,
        weekly_window=weekly_window,
        monthly_window=monthly_window,
    )
    sessions = inputs.index[inputs.index > anchor]
    if inputs.loc[sessions].isna().any().any():
        raise ValueError("Incomplete HAR inputs after first_cutoff.")
    # Session 21 still uses the old fit. Its close becomes the cutoff for 22.
    start = ((len(sessions) - 1) // refit_every) * refit_every
    cutoff = anchor if start == 0 else sessions[start - 1]
    history = inputs.loc[:cutoff]
    digest = pd.util.hash_pandas_object(history, index=True).to_numpy().tobytes()
    metadata = {
        "version": 1,
        "first_cutoff": anchor.isoformat(),
        "cutoff": cutoff.isoformat(),
        "refit_every": refit_every,
        "horizon": horizon,
        "weekly_window": weekly_window,
        "monthly_window": monthly_window,
        "history_sha256": hashlib.sha256(digest).hexdigest(),
    }
    model = HARForecaster()
    path = state_dir / f"har-{cutoff:%Y-%m-%d}.json"
    if path.exists():
        state = load_object(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or state.get("metadata") != metadata:
            raise ValueError(
                "HAR checkpoint metadata mismatch. Check history or configuration."
            )
        values = state.get("coefficients")
        if not isinstance(values, dict) or not all(
            type(x) in (int, float) and math.isfinite(x) for x in values.values()
        ):
            raise ValueError("Invalid HAR coefficients.")
        coefficients = pd.Series(values, dtype=float)
    else:
        train = add_vol_targets(history, horizon=horizon)
        coefficients = model.fit_supervised(train)
        payload = json.dumps(
            {"metadata": metadata, "coefficients": coefficients.to_dict()},
            allow_nan=False,
            indent=2,
        )
        state_dir.mkdir(parents=True, exist_ok=True)
        # Readers must never observe a half-written fit.
        with NamedTemporaryFile(dir=state_dir, mode="w", delete=False) as tmp:
            tmp.write(payload)
        Path(tmp.name).replace(path)

    return model.predict_from_coefficients(
        inputs.loc[[origin]], coefficients, for_decision=True
    )
