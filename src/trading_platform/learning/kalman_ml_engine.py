"""Machine Learning Feature Engine & 1D Kalman Zero-Lag Trend Filter.

Provides:
1. 1D Discrete Kalman Filter:
   - Removes high-frequency Gaussian microstructure noise from candle closes.
   - Outputs a zero-lag instantaneous state estimate (fair price) and slope momentum.
2. Machine Learning Multi-Feature Win Probability Classifier:
   - Combines Orderbook Imbalance, CVD delta, VPIN toxicity, ATR volatility,
     RSI divergence, and Macro lead-lag into an institutional Win Odds estimate (0% - 100%).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass
class KalmanTrendResult:
    estimated_price: float
    kalman_slope: float       # Positive = upward momentum, Negative = downward
    trend_state: str          # "STRONG_BULLISH", "BULLISH", "BEARISH", "STRONG_BEARISH", "NEUTRAL"
    noise_variance: float


MIN_EMPIRICAL_SAMPLES = 20


@dataclass
class MLWinProbabilityResult:
    win_probability_pct: float
    expected_value_r: float
    confidence_tier: str      # "ELITE_HIGH_EDGE", "MODERATE_EDGE", "MARGINAL", "NEGATIVE_EDGE"
    feature_contributions: dict[str, float]
    empirical: bool = False
    sample_size: int = 0


class Kalman1DFilter:
    """1D Kalman Filter estimating zero-lag fair value and slope momentum."""

    def __init__(self, process_variance: float = 1e-4, measurement_variance: float = 1e-2) -> None:
        self.q = process_variance
        self.r = measurement_variance
        self.state: float | None = None
        self.covariance: float = 1.0

    def update(self, measurement: float) -> float:
        if self.state is None:
            self.state = measurement
            return measurement

        # Prediction phase
        prior_state = self.state
        prior_cov = self.covariance + self.q

        # Update phase
        kalman_gain = prior_cov / (prior_cov + self.r)
        self.state = prior_state + kalman_gain * (measurement - prior_state)
        self.covariance = (1.0 - kalman_gain) * prior_cov

        return self.state


def compute_kalman_trend(closes: list[float]) -> KalmanTrendResult:
    """Run Kalman filter over price series to extract true zero-lag trend."""
    if not closes:
        return KalmanTrendResult(0.0, 0.0, "NEUTRAL", 0.0)

    kf = Kalman1DFilter(process_variance=1e-4, measurement_variance=2e-3)
    estimates: list[float] = []
    for c in closes:
        estimates.append(kf.update(c))

    last_est = estimates[-1]
    prev_est = estimates[-2] if len(estimates) > 1 else last_est
    slope = ((last_est - prev_est) / prev_est) * 100.0 if prev_est > 0 else 0.0

    if slope >= 0.15:
        state = "STRONG_BULLISH"
    elif slope > 0.03:
        state = "BULLISH"
    elif slope <= -0.15:
        state = "STRONG_BEARISH"
    elif slope < -0.03:
        state = "BEARISH"
    else:
        state = "NEUTRAL"

    return KalmanTrendResult(
        estimated_price=round(last_est, 2 if last_est > 10 else 4),
        kalman_slope=round(slope, 3),
        trend_state=state,
        noise_variance=round(kf.covariance, 6),
    )


def compute_ml_win_probability(
    direction: str,
    vpin: float,
    cvd_buy_ratio: float,
    rsi_14: float,
    htf_aligned: bool,
    lead_lag_boost: float,
    hummingbot_pass_ratio: float,
    empirical_win_rate: float | None = None,
    sample_size: int = 0,
    reward_risk: float = 2.0,
) -> MLWinProbabilityResult:
    """Win probability for a setup.

    The hand-set feature weights below are NOT trained, so their output is reported only as
    diagnostic `feature_contributions`. The returned probability is neutral (50%, tier
    "UNCALIBRATED", EV 0) unless an empirical win rate from live trades with sample_size >= 20
    is supplied; then it is the Beta(2,2)-shrunk empirical rate: (wins + 2) / (n + 4).
    empirical_win_rate may be given as a fraction (0..1) or a percent (0..100).
    """
    # Baseline prior probability
    logit = 0.0  # 50% baseline log-odds

    features: dict[str, float] = {}

    # Feature 1: CVD Order Flow delta
    if direction == "LONG":
        cvd_contrib = (cvd_buy_ratio - 50.0) * 0.025
    else:
        cvd_contrib = (50.0 - cvd_buy_ratio) * 0.025
    logit += cvd_contrib
    features["cvd_flow"] = round(cvd_contrib, 2)

    # Feature 2: Microstructure Toxicity (Low VPIN is favorable)
    vpin_contrib = (0.25 - vpin) * 2.0
    logit += vpin_contrib
    features["vpin_microstructure"] = round(vpin_contrib, 2)

    # Feature 3: HTF Alignment
    htf_contrib = 0.45 if htf_aligned else -0.65
    logit += htf_contrib
    features["htf_alignment"] = round(htf_contrib, 2)

    # Feature 4: Hummingbot Strategy Confluence
    hb_contrib = (hummingbot_pass_ratio - 0.7) * 1.5
    logit += hb_contrib
    features["hummingbot_gate"] = round(hb_contrib, 2)

    # Feature 5: Macro Lead-Lag Boost
    lead_contrib = lead_lag_boost * 0.35
    logit += lead_contrib
    features["uncalibrated_logit"] = round(logit, 2)
    features["macro_lead_lag"] = round(lead_contrib, 2)

    if empirical_win_rate is None or sample_size < MIN_EMPIRICAL_SAMPLES:
        return MLWinProbabilityResult(
            win_probability_pct=50.0,
            expected_value_r=0.0,
            confidence_tier="UNCALIBRATED",
            feature_contributions=features,
            empirical=False,
            sample_size=int(sample_size),
        )

    wr = empirical_win_rate / 100.0 if empirical_win_rate > 1.0 else empirical_win_rate
    wr = max(0.0, min(1.0, wr))
    wins = wr * sample_size
    win_prob = (wins + 2.0) / (sample_size + 4.0)
    win_prob_pct = round(win_prob * 100.0, 1)
    ev_r = round((win_prob * reward_risk) - (1.0 - win_prob), 2)

    if win_prob_pct >= 65.0:
        tier = "ELITE_HIGH_EDGE"
    elif win_prob_pct >= 55.0:
        tier = "MODERATE_EDGE"
    elif win_prob_pct >= 48.0:
        tier = "MARGINAL"
    else:
        tier = "NEGATIVE_EDGE"

    return MLWinProbabilityResult(
        win_probability_pct=win_prob_pct,
        expected_value_r=ev_r,
        confidence_tier=tier,
        feature_contributions=features,
        empirical=True,
        sample_size=int(sample_size),
    )
