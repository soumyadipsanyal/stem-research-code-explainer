"""Integrate a harmonic oscillator with velocity Verlet and with Euler's method, and compare the energy."""


def accel(x: float) -> float:
    return -x


def velocity_verlet(x: float, v: float, h: float, n: int) -> tuple[float, float]:
    a = accel(x)
    for _ in range(n):
        v_half = v + 0.5 * h * a
        x = x + h * v_half
        a = accel(x)
        v = v_half + 0.5 * h * a
    return x, v


def euler(x: float, v: float, h: float, n: int) -> tuple[float, float]:
    for _ in range(n):
        x, v = x + h * v, v + h * accel(x)
    return x, v


def energy(x: float, v: float) -> float:
    return 0.5 * v * v + 0.5 * x * x


if __name__ == "__main__":
    for method in (velocity_verlet, euler):
        print(method.__name__, energy(*method(1.0, 0.0, 0.1, 10_000)))
