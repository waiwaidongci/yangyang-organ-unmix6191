"""留样窗内各成分对四麦均方误差的降幅归因。

沿用校准段拟合出的中心、混合与解混系数。以校准均值作为“一个成分都不放”的
起点，按所有成分重建顺序（排列）逐一加入成分，记录每次加入带来的均方误差
降幅，再对全部顺序取平均。同一取值的所有排列平均即该成分的 Shapley 值，因此
同一窗口内各成分在同一路麦上的降幅之和，恰好等于“校准均值 → 全成分重建”的
总降幅。降幅为负时照实保留，表示加入该成分反而使该路麦的误差变大。

窗口按绝对采样点每 10 ms 切分，与 `holdout_review` 保持同一时间轴。被剔除的
留样点在计算中跳过，但仍保留在窗口清单里；整窗无点可算时各成分取值为空。
"""

from itertools import permutations

import numpy as np

from .diagnostics import REVIEW_WINDOW_MS
from .schema import MIC_KEYS
from .separation import Separation


def _window_reduction(
    scores: np.ndarray,
    mixing: np.ndarray,
    mean: np.ndarray,
    microphones: np.ndarray,
    positions: np.ndarray,
) -> np.ndarray:
    """返回形状 (成分数, 麦数) 的平均均方误差降幅。"""
    component_count = mixing.shape[1]
    held = microphones[positions]
    # 每个采样点上各成分对每路麦的实际贡献：scores[:, k] * mixing[mic, k]。
    contributions = scores[positions][:, :, None] * mixing.T[None, :, :]
    total = np.zeros((component_count, mixing.shape[0]))
    orders = list(permutations(range(component_count)))
    for order in orders:
        included = np.zeros_like(held)
        previous = np.mean(np.square(held - mean), axis=0)
        for index in order:
            included = included + contributions[:, index, :]
            current = np.mean(np.square(held - (mean + included)), axis=0)
            total[index] += previous - current
            previous = current
    return total / len(orders)


def attribution_rows(
    rows: list[dict],
    microphones: np.ndarray,
    calibration_count: int,
    separation: Separation,
    excluded_samples: set[int] | None = None,
) -> list[dict]:
    excluded = excluded_samples or set()
    rate = rows[0]["sample_rate_hz"]
    window_samples = round(rate * REVIEW_WINDOW_MS / 1000)
    positions = {row["sample_index"]: index for index, row in enumerate(rows)}
    holdout = rows[calibration_count:]
    first_index = holdout[0]["sample_index"]
    last_index = holdout[-1]["sample_index"]
    component_count = separation.mixing.shape[1]

    records = []
    for start in range(first_index, last_index + 1, window_samples):
        stop = min(start + window_samples, last_index + 1)
        kept = [positions[index] for index in range(start, stop) if index not in excluded]
        values = (
            _window_reduction(
                separation.scores, separation.mixing, separation.mean, microphones,
                np.asarray(kept, dtype=int),
            )
            if kept
            else None
        )
        window = [rows[positions[index]] for index in range(start, stop)]
        for component_index, component in enumerate(
            f"ic_{number + 1}" for number in range(component_count)
        ):
            record = {
                "first_id": window[0]["id"],
                "first_sample": start,
                "last_sample": stop - 1,
                "start_ms": 1000 * start / rate,
                "end_ms_exclusive": 1000 * stop / rate,
                "sample_count": len(kept),
                "excluded_count": (stop - start) - len(kept),
                "component": component,
            }
            record.update({
                key: (float(values[component_index, mic]) if values is not None else None)
                for mic, key in enumerate(MIC_KEYS)
            })
            records.append(record)
    return records
