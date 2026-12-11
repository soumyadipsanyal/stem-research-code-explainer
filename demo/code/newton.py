"""Find a root of f(x) = 0 with Newton's method."""


def newton(f, df, x0: float, tol: float = 1e-12, max_steps: int = 50) -> float:
    x = x0
    for _ in range(max_steps):
        slope = df(x)
        if slope == 0:
            raise ZeroDivisionError("zero derivative: the tangent never crosses zero")
        x_new = x - f(x) / slope
        if abs(x_new - x) < tol:
            return x_new
        x = x_new
    raise RuntimeError(f"no convergence after {max_steps} steps")


if __name__ == "__main__":
    print(newton(lambda x: x * x - 2, lambda x: 2 * x, 1.0))
