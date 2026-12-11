"""Sample the distribution pi(x) ~ exp(-x**4 + 2 x**2) with a Markov chain."""
import math
import random


def log_weight(x: float) -> float:
    return -x**4 + 2.0 * x**2


def metropolis(n_steps: int, step: float = 1.5, seed: int = 1) -> tuple[list[float], float]:
    """Returns the chain and the fraction of accepted moves."""
    rng = random.Random(seed)
    x, samples, accepted = 0.0, [], 0
    for _ in range(n_steps):
        y = x + rng.uniform(-step, step)  # symmetric proposal
        if rng.random() < math.exp(min(0.0, log_weight(y) - log_weight(x))):
            x = y
            accepted += 1
        samples.append(x)  # after a rejected move the old x is counted again
    return samples, accepted / n_steps


if __name__ == "__main__":
    chain, rate = metropolis(100_000)
    print(f"acceptance {rate:.2f}, <x^2> = {sum(v * v for v in chain) / len(chain):.3f}")
