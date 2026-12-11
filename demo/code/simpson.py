"""Integrate a function with the composite trapezoidal and Simpson rules."""
import math


def trapezoid(f, a: float, b: float, n: int) -> float:
    h = (b - a) / n
    return h * (0.5 * (f(a) + f(b)) + sum(f(a + i * h) for i in range(1, n)))


def simpson(f, a: float, b: float, n: int) -> float:
    if n % 2:
        raise ValueError("Simpson's rule needs an even number of panels")
    h = (b - a) / n
    total = f(a) + f(b)
    total += 4 * sum(f(a + i * h) for i in range(1, n, 2))
    total += 2 * sum(f(a + i * h) for i in range(2, n, 2))
    return h * total / 3


if __name__ == "__main__":
    for n in (4, 8, 16):
        print(n, trapezoid(math.sin, 0, math.pi, n) - 2, simpson(math.sin, 0, math.pi, n) - 2)
