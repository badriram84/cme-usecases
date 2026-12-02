"""Shared fitting helpers for the pricing variants: robust fit, robust spread, design matrix, logit share."""
import numpy as np
import pandas as pd


def _robust_fit(X: np.ndarray, y: np.ndarray, keep_limit: float = 2.5) -> np.ndarray:
    """Residuals of y on the columns of X (a constant is added), fitted three times, each time without the points far from the
    previous fit (more than keep_limit robust sigmas), so the planted or accidental outliers do not pull the baseline."""
    cols = [np.ones(len(y))] + [X[:, j] for j in range(X.shape[1]) if np.ptp(X[:, j]) > 1e-9]
    A = np.column_stack(cols)
    keep = np.ones(len(y), bool)
    resid = y - np.mean(y)
    for _ in range(3):
        if keep.sum() < A.shape[1] + 2:
            break
        coef = np.linalg.lstsq(A[keep], y[keep], rcond=None)[0]
        resid = y - A @ coef
        sd = 1.4826 * np.median(np.abs(resid[keep] - np.median(resid[keep]))) or 1e-6
        keep = np.abs(resid) <= keep_limit * sd
    return resid


def _robust_sigma(r: np.ndarray, floor: float) -> float:
    r = r[np.isfinite(r)]
    return max(1.4826 * float(np.median(np.abs(r - np.median(r)))) if len(r) else 0.0, floor)

def _design(g: pd.DataFrame) -> np.ndarray:
    bowl = g["section"].astype(str).str[0]
    face = np.log(np.maximum(g["avg_face"].to_numpy(float), 1e-6)) if "avg_face" in g.columns else np.zeros(len(g))
    return np.column_stack([g["seat_value"].to_numpy(float), (bowl == "2").to_numpy(float), (bowl == "F").to_numpy(float), face])


def _logit_share(sold: np.ndarray, seats: np.ndarray) -> np.ndarray:
    p = np.clip((sold + 0.5) / (seats + 1.0), 0.01, 0.995)
    return np.log(p) - np.log(1 - p)

