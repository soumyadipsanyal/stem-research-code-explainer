These short notes come with Research Library so that you can try it before adding books of your own. They cover a few standard numerical methods, and each method has a small program in the demo/code folder. Select some code there, or put the cursor inside a function, and ask the library for the theory behind it.

The notes are written for this purpose and may be used and shared freely.

## 1 Sampling

Many quantities in science are averages over a probability distribution. Monte Carlo methods estimate them from random samples, either drawn independently or produced by a Markov chain.

### 1.1 Direct sampling and the estimate of π

Direct sampling draws independent random points from a known distribution. The classic example estimates π. Throw N points uniformly into the square [−1, 1] × [−1, 1] and count the hits, the points that land inside the unit circle x² + y² < 1. The circle covers π/4 of the square, so

> π ≈ 4 N_hits / N.      (1.1)

Each throw is a Bernoulli trial with success probability p = π/4, so the number of hits has variance N p (1 − p), and the statistical error of the estimate (1.1) is 4 √(p (1 − p) / N), about 1.64 / √N. The error falls like 1/√N whatever the dimension of the problem: one more correct decimal digit needs a hundred times more samples.

### 1.2 Markov chains and the Metropolis rule

When a distribution π(x) can be evaluated but not sampled directly, a Markov chain can sample it instead. From the current state x the chain proposes a move to a state y and then accepts or rejects it. In the long run the chain samples π if every state can be reached and the moves satisfy detailed balance:

> π(x) P(x → y) = π(y) P(y → x).      (1.2)

For a symmetric proposal, where a move from x to y is proposed as often as the move back, the Metropolis rule satisfies (1.2) by accepting the move with probability

> p_accept(x → y) = min(1, π(y) / π(x)).      (1.3)

A rejected move is not thrown away: the chain stays at x, and x is counted again. Only the ratio π(y) / π(x) enters, so the normalisation of π is never needed. For a Boltzmann distribution π(x) ∝ exp(−E(x) / T) the ratio is exp(−ΔE / T), and a move that lowers the energy is always accepted.

```
procedure metropolis-step
    propose y from x with a symmetric proposal
    draw r uniformly from [0, 1)
    if r < π(y) / π(x) then x ← y
    record x, also when the move was rejected
```

**Algorithm 1.1** metropolis-step. One step of the Metropolis algorithm for a target distribution π.

The size of the proposed steps is a compromise. Small steps are almost always accepted, but the chain moves slowly and successive states are strongly correlated. Large steps are mostly rejected, and the chain stays where it is. An acceptance rate between about 30 and 60 percent is a common rule of thumb.

### 1.3 Error bars for correlated samples

Successive states of a Markov chain are correlated, so the naive error σ / √N of a mean is too small. The blocking (or binning) method corrects it without modelling the correlations. Split the N samples into M blocks of length B = N / M, average each block, and compute the error of the mean from the spread of the block averages:

> error ≈ √( var(block averages) / (M − 1) ).      (1.4)

As B grows the block averages become independent, and the estimate (1.4) rises to a plateau, which is the correct error bar. The ratio of the squared plateau error to the squared naive error is about 2τ, where τ is the integrated autocorrelation time: the run holds only about N / (2τ) independent samples.

## 2 Integration and roots

### 2.1 The trapezoidal and Simpson rules

To integrate a smooth function f over [a, b], divide the interval into n panels of width h = (b − a) / n, with points x_i = a + i h. The trapezoidal rule joins neighbouring points by straight lines:

> T = h [ f(x_0) / 2 + f(x_1) + … + f(x_(n−1)) + f(x_n) / 2 ].      (2.1)

Its error falls like h². Simpson's rule fits a parabola through each pair of panels, so it needs an even number of panels, and it weights the points 1, 4, 2, 4, …, 2, 4, 1:

> S = (h / 3) [ f(x_0) + 4 f(x_1) + 2 f(x_2) + 4 f(x_3) + … + 4 f(x_(n−1)) + f(x_n) ].      (2.2)

Its error falls like h⁴, so halving h makes the error about sixteen times smaller, and the rule is exact for polynomials of degree up to three. Comparing the results for n and 2n panels gives a cheap estimate of the error.

### 2.2 Newton's method

Newton's method finds a root of f(x) = 0 by following the tangent at the current guess to the point where it crosses zero:

> x_(k+1) = x_k − f(x_k) / f′(x_k).      (2.3)

Close to a simple root the convergence is quadratic: the number of correct digits roughly doubles with every step. Far from a root the method can overshoot, cycle or diverge, and it breaks down where f′(x_k) is zero or nearly so. In practice one stops when |x_(k+1) − x_k| falls below a tolerance, and gives up after a fixed number of steps.

## 3 Differential equations

### 3.1 Euler's method

For an ordinary differential equation dy/dt = f(t, y), Euler's method takes a step of size h along the current slope:

> y_(n+1) = y_n + h f(t_n, y_n).      (3.1)

The error of a single step is of order h², and the error accumulated over a fixed time is of order h, so the method is of first order. For an oscillator it is also unstable: the energy grows with every step.

### 3.2 The leapfrog (velocity Verlet) method

For Newton's equations of motion dx/dt = v, dv/dt = a(x), the velocity Verlet method updates the velocity in two half steps around a full step of the position:

> v_(n+1/2) = v_n + (h / 2) a(x_n)
> x_(n+1) = x_n + h v_(n+1/2)
> v_(n+1) = v_(n+1/2) + (h / 2) a(x_(n+1)).      (3.2)

The method is of second order and time reversible, and it is symplectic: it preserves volume in phase space. The energy is therefore not conserved exactly, but it oscillates around its true value without drifting, even over very long runs. This is why molecular dynamics uses it.
