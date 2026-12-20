import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from xgboost import XGBRegressor


def nonnegative_predictions(values) -> np.ndarray:
    """Reject invalid model output before clipping valid negative predictions."""
    predictions = np.asarray(values, dtype=float)
    if not np.isfinite(predictions).all():
        raise ValueError('Model returned non-finite predictions.')
    return predictions.clip(min=0)


def percentage_metrics(y_true, y_pred) -> dict:
    """MAPE in percent on nonzero actuals; zero actuals are explicitly excluded."""
    actual = np.asarray(y_true, dtype=float)
    predicted = np.asarray(y_pred, dtype=float)
    if actual.shape != predicted.shape or actual.ndim != 1:
        raise ValueError('MAPE requires matching one-dimensional arrays.')
    if not np.isfinite(actual).all() or not np.isfinite(predicted).all():
        raise ValueError('MAPE requires finite actuals and predictions.')
    if (actual < 0).any():
        raise ValueError('PM2.5 concentrations must be nonnegative.')
    valid = actual != 0
    count = int(valid.sum())
    mape = float(np.mean(np.abs(predicted[valid] - actual[valid]) / np.abs(actual[valid])) * 100) if count else None
    return {'mape': mape, 'mape_n': count, 'mape_excluded_zero': int((actual == 0).sum())}

def concentration_metrics(y_true, y_pred) -> list[dict]:
    """Diagnostic groups use raw actual PM2.5, with lower-inclusive boundaries."""
    actual = np.asarray(y_true, dtype=float)
    predicted = np.asarray(y_pred, dtype=float)
    percentage_metrics(actual, predicted)  # Validate pairing and finite values first.
    bounds = (0, 5, 10, 15, 25, 35)
    rows = []
    for index, lower in enumerate(bounds):
        upper = bounds[index + 1] if index + 1 < len(bounds) else None
        selected = actual >= lower
        if upper is not None:
            selected &= actual < upper
        count = int(selected.sum())
        rows.append({
            'lower': lower, 'upper': upper,
            'range': f'{lower}–<{upper}' if upper is not None else f'≥{lower}',
            'n': count,
            'mae': float(np.mean(np.abs(predicted[selected] - actual[selected]))) if count else None,
            **percentage_metrics(actual[selected], predicted[selected]),
        })
    return rows


def evaluate(model: XGBRegressor, X: pd.DataFrame, y: pd.Series, label: str) -> dict:
    pred = model.predict(X)
    mae = mean_absolute_error(y, pred)
    rmse = np.sqrt(mean_squared_error(y, pred))
    r2 = r2_score(y, pred)
    print(f"  [{label}] MAE={mae:.3f} RMSE={rmse:.3f} R2={r2:.4f}")
    return {'label': label, 'mae': mae, 'rmse': rmse, 'r2': r2, 'n': len(y)}

def _metrics(y_true: np.ndarray, y_pred: np.ndarray, threshold: float) -> dict:
    mae  = float(np.mean(np.abs(y_pred - y_true)))
    rmse = float(np.sqrt(np.mean((y_pred - y_true) ** 2)))
    bias = float(np.mean(y_pred - y_true))
    ss_res = np.sum((y_pred - y_true) ** 2)
    ss_tot = np.sum((y_true - y_true.mean()) ** 2)
    r2   = float(1 - ss_res / ss_tot) if ss_tot > 0 else np.nan
    high_true = y_true >= threshold
    if high_true.sum() == 0:
        recall = np.nan
    else:
        recall = float((y_pred[high_true] >= threshold).mean())
    return {'mae': mae, 'rmse': rmse, 'bias': bias, 'r2': r2, 'high_recall': recall,
            **percentage_metrics(y_true, y_pred)}
