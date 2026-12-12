"""Baseflow separation using digital filter methods.

Implements two widely-used recursive digital filters:

- **Lyne–Hollick** (1979) — single-parameter filter, the most common
  automated baseflow separation technique.
- **Eckhardt** (2005) — two-parameter filter that accounts for the
  maximum baseflow index (BFI_max).

Each method operates on a daily discharge series and returns a DataFrame
with ``total``, ``baseflow``, and ``quickflow`` columns. Missing calendar days
separate independent runs. The BFI is computed over all observed flows.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class BaseflowResult:
    """Result of baseflow separation.

    Attributes
    ----------
    df:
        DataFrame with ``total``, ``baseflow``, ``quickflow`` columns
        and the original DatetimeIndex.
    bfi:
        Baseflow Index — ratio of total baseflow to total discharge.
    method:
        Name of the filter used.
    """

    df: pd.DataFrame
    bfi: float
    method: str


def _separate_runs(
    discharge: pd.Series,
    method: str,
    separate: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]],
) -> BaseflowResult:
    """Filter in date order without carrying state across unobserved days."""
    observed = discharge.dropna()
    q = observed.to_numpy(dtype=float)
    if not len(q):
        empty = pd.DataFrame({"total": [], "baseflow": [], "quickflow": []})
        return BaseflowResult(df=empty, bfi=0.0, method=method)

    if isinstance(observed.index, pd.DatetimeIndex):
        # Count local calendar days, including across daylight-saving changes.
        days = observed.index.tz_localize(None).normalize()
        order = days.argsort(kind="stable")
        steps = np.diff(days[order])
        # An undated observation has no known neighbour on either side.
        breaks = np.flatnonzero((steps > np.timedelta64(1, "D")) | np.isnat(steps)) + 1
        baseflow, quickflow = np.empty_like(q), np.empty_like(q)
        for run in np.split(order, breaks):
            # Scatter back to the original rows, even for an unsorted record.
            baseflow[run], quickflow[run] = separate(q[run])
    else:
        baseflow, quickflow = separate(q)

    result_df = pd.DataFrame(
        {"total": q, "baseflow": baseflow, "quickflow": quickflow}, index=observed.index
    )
    bfi = float(baseflow.sum() / q.sum()) if q.sum() > 0 else 0.0
    logger.info("%s: BFI=%.3f", method, bfi)
    return BaseflowResult(df=result_df, bfi=bfi, method=method)


def lyne_hollick(
    discharge: pd.Series,
    *,
    alpha: float = 0.925,
    n_passes: int = 3,
) -> BaseflowResult:
    """Separate baseflow using the Lyne–Hollick recursive digital filter.

    Parameters
    ----------
    discharge:
        Daily discharge series with a DatetimeIndex.
    alpha:
        Filter parameter (0 < α < 1).  Higher values yield less baseflow.
        Default 0.925 is the value recommended by Nathan & McMahon (1990).
    n_passes:
        Number of forward/backward filter passes (typically 3).

    Returns
    -------
    A :class:`BaseflowResult` with separated components and BFI.
    """
    return _separate_runs(discharge, "lyne_hollick", lambda q: _lyne_hollick(q, alpha, n_passes))


def _lyne_hollick(q: np.ndarray, alpha: float, n_passes: int) -> tuple[np.ndarray, np.ndarray]:
    n = len(q)
    qf = np.zeros(n)

    for pass_num in range(n_passes):
        if pass_num % 2 == 0:
            rng = range(1, n)  # forward
        else:
            rng = range(n - 2, -1, -1)  # backward

        for i in rng:
            qf[i] = alpha * qf[i - 1 if pass_num % 2 == 0 else i + 1] + ((1 + alpha) / 2) * (q[i] - q[i - 1 if pass_num % 2 == 0 else i + 1])
            qf[i] = max(0.0, qf[i])
            qf[i] = min(qf[i], q[i])

    return np.clip(q - qf, 0, q), qf


def eckhardt(
    discharge: pd.Series,
    *,
    alpha: float = 0.98,
    bfi_max: float = 0.80,
) -> BaseflowResult:
    """Separate baseflow using the Eckhardt two-parameter digital filter.

    Parameters
    ----------
    discharge:
        Daily discharge series with a DatetimeIndex.
    alpha:
        Recession constant (typically 0.95–0.99).
    bfi_max:
        Maximum baseflow index — depends on aquifer type:
        - 0.80 for perennial streams with porous aquifers
        - 0.50 for ephemeral streams with porous aquifers
        - 0.25 for perennial streams with hard-rock aquifers

    Returns
    -------
    A :class:`BaseflowResult` with separated components and BFI.
    """
    return _separate_runs(discharge, "eckhardt", lambda q: _eckhardt(q, alpha, bfi_max))


def _eckhardt(q: np.ndarray, alpha: float, bfi_max: float) -> tuple[np.ndarray, np.ndarray]:
    n = len(q)
    bf = np.zeros(n)
    bf[0] = min(q[0], q[0] * bfi_max)

    for i in range(1, n):
        numerator = (1 - bfi_max) * alpha * bf[i - 1] + (1 - alpha) * bfi_max * q[i]
        denominator = 1 - alpha * bfi_max
        bf[i] = numerator / denominator
        bf[i] = min(bf[i], q[i])
        bf[i] = max(bf[i], 0.0)

    return bf, q - bf


def ukih(
    discharge: pd.Series,
    *,
    block_size: int = 5,
) -> BaseflowResult:
    """Separate baseflow using the UKIH smoothed-minima (sliding-interval) method.

    The record is divided into non-overlapping blocks of ``block_size``
    days. The minimum discharge in each block is a candidate turning
    point if 0.9 times its value is less than both neighbouring block
    minima. Baseflow is then linearly interpolated between turning
    points and capped at the observed discharge.

    Parameters
    ----------
    discharge:
        Daily discharge series with a DatetimeIndex.
    block_size:
        Number of days per non-overlapping block (N). Default 5, as
        recommended by the Institute of Hydrology (1980).

    Returns
    -------
    A :class:`BaseflowResult` with separated components and BFI.

    References
    ----------
    Institute of Hydrology (1980). Low Flow Studies Report No. 1.
    Wallingford, UK.
    """
    return _separate_runs(discharge, "ukih", lambda q: _ukih(q, block_size))


def _ukih(q: np.ndarray, block_size: int) -> tuple[np.ndarray, np.ndarray]:
    n = len(q)

    # Step 1: divide into non-overlapping blocks; record each block's
    # minimum value and its position in the full series.
    block_min_positions: list[int] = []
    block_min_values: list[float] = []
    for start in range(0, n, block_size):
        end = min(start + block_size, n)
        block = q[start:end]
        local_pos = start + int(np.argmin(block))
        block_min_positions.append(local_pos)
        block_min_values.append(float(block[np.argmin(block)]))

    # Step 2: a block minimum Q_i is a turning point if 0.9 * Q_i is
    # less than both neighbouring block minima. Endpoints check only
    # their single available neighbour.
    turning_positions: list[int] = []
    turning_values: list[float] = []

    m = len(block_min_values)
    for i in range(m):
        qi = block_min_values[i]
        is_turning = True
        if i > 0 and not (0.9 * qi < block_min_values[i - 1]):
            is_turning = False
        if i < m - 1 and not (0.9 * qi < block_min_values[i + 1]):
            is_turning = False
        if is_turning:
            turning_positions.append(block_min_positions[i])
            turning_values.append(qi)

    # Step 3: linearly interpolate baseflow between turning points,
    # flat-extending before the first and after the last. Fall back
    # to a flat line at the overall minimum if no turning points exist.
    if turning_positions:
        positions = np.arange(n)
        baseflow = np.interp(positions, turning_positions, turning_values)
    else:
        baseflow = np.full(n, float(np.min(q)))

    # Step 4: cap baseflow at observed total flow and ensure non-negative.
    baseflow = np.clip(baseflow, 0.0, q)

    return baseflow, q - baseflow
