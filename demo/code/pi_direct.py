"""Estimate pi by throwing random points into a square (direct sampling)."""
import random


def estimate_pi(n_trials: int, seed: int = 1) -> float:
    rng = random.Random(seed)
    n_hits = 0
    for _ in range(n_trials):
        x, y = rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0)
        if x * x + y * y < 1.0:
            n_hits += 1
    return 4.0 * n_hits / n_trials


if __name__ == "__main__":
    for n in (100, 10_000, 1_000_000):
        print(n, estimate_pi(n))
