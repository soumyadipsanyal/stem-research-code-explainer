"""Error bar of a mean from correlated samples, by blocking (binning)."""
import statistics


def block_error(samples: list[float], block: int) -> float:
    m = len(samples) // block
    means = [statistics.fmean(samples[i * block:(i + 1) * block]) for i in range(m)]
    return (statistics.pvariance(means) / (m - 1)) ** 0.5


def error_plateau(samples: list[float]) -> list[tuple[int, float]]:
    """Error estimates for block lengths 1, 2, 4, ...; read the error bar off the plateau."""
    out, block = [], 1
    while len(samples) // block >= 32:
        out.append((block, block_error(samples, block)))
        block *= 2
    return out
