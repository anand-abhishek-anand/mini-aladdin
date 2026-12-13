"""Portfolio optimisation under limits (pure: arrays in, weights out).

Every problem here is *convex*: minimise a bowl-shaped function (variance) over a region with
flat sides (the limits). Such a problem has one best value, and the interior-point solver
(Clarabel) either finds it or proves that no portfolio satisfies the limits. There is no luck of
the starting point involved.

    weights   w >= 0, sum(w) = 1
    limits    min <= w_i <= max;  sum over a sector <= sector cap;
              turnover = 1/2 * sum |w_i - current_i| <= limit

|w - current| is not smooth, so an extra variable t_i >= |w_i - current_i| is added per stock:
two straight lines instead of one corner.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import clarabel
import numpy as np
from scipy import sparse

TOLERANCE = 1e-6


class InfeasibleError(ValueError):
    """No portfolio satisfies the limits. The message says which limit and by how much."""


class NoExcessReturnError(ValueError):
    """No allowed portfolio is expected to earn more than the risk-free rate."""


class SolverError(RuntimeError):
    """The solver stopped without an answer (numerical trouble, not infeasibility)."""


@dataclass(frozen=True)
class Limits:
    max_weight: float = 1.0
    min_weight: float = 0.0
    max_sector: float | None = None
    max_turnover: float | None = None  # one-way: the share of the portfolio that is replaced


@dataclass(frozen=True)
class Problem:
    """The limits applied to a given list of stocks, as matrices over x = [w, t]."""

    symbols: tuple[str, ...]
    sectors: tuple[str, ...]
    current: np.ndarray | None  # today's weights (sum 1); needed for turnover
    limits: Limits

    @property
    def n(self) -> int:
        return len(self.symbols)

    def matrices(
        self, turnover: float | None
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """(A, b, G, h) with A x = b and G x <= h."""
        n = self.n
        eye, zero = np.eye(n), np.zeros((n, n))
        a = np.concatenate([np.ones(n), np.zeros(n)])[None, :]
        rows = [np.hstack([eye, zero]), np.hstack([-eye, zero])]
        rhs = [np.full(n, self.limits.max_weight), np.full(n, -self.limits.min_weight)]
        if self.limits.max_sector is not None:
            for sector in sorted(set(self.sectors)):
                member = np.array([s == sector for s in self.sectors], dtype=float)
                rows.append(np.concatenate([member, np.zeros(n)])[None, :])
                rhs.append(np.array([self.limits.max_sector]))
        current = self.current if self.current is not None else np.zeros(n)
        rows += [np.hstack([eye, -eye]), np.hstack([-eye, -eye])]  # |w - current| <= t
        rhs += [current, -current]
        # t <= 2 always holds for real weights; it keeps t bounded when nothing else does.
        rows.append(np.hstack([zero, eye]))
        rhs.append(np.full(n, 2.0))
        if turnover is not None:
            rows.append(np.concatenate([np.zeros(n), np.ones(n)])[None, :])
            rhs.append(np.array([2 * turnover]))
        return a, np.ones(1), np.vstack(rows), np.concatenate(rhs)


def turnover(weights: np.ndarray, current: np.ndarray) -> float:
    """One-way turnover: selling 10% and buying 10% of something else is 10%."""
    return float(np.abs(weights - current).sum() / 2)


def _solve(
    p: np.ndarray, q: np.ndarray, a: np.ndarray, b: np.ndarray, g: np.ndarray, h: np.ndarray
) -> np.ndarray | None:
    """min 1/2 x'Px + q'x  s.t.  A x = b, G x <= h. None when proven infeasible."""
    settings = clarabel.DefaultSettings()
    settings.verbose = False
    for name in ("tol_gap_abs", "tol_gap_rel", "tol_feas"):
        setattr(settings, name, 1e-10)
    solution = clarabel.DefaultSolver(
        sparse.csc_matrix(np.triu(p)),
        q,
        sparse.csc_matrix(np.vstack([a, g])),
        np.concatenate([b, h]),
        [clarabel.ZeroConeT(len(b)), clarabel.NonnegativeConeT(len(h))],
        settings,
    ).solve()
    status = str(solution.status)
    if status in ("Solved", "AlmostSolved"):
        return np.asarray(solution.x)
    if "PrimalInfeasible" in status:
        return None
    raise SolverError(f"The optimiser stopped without an answer ({status})")


def _pct(value: float) -> str:
    return f"{value * 100:.4g}%"


def check_feasible(problem: Problem) -> None:
    """Explain impossible limits in words before any optimisation."""
    n, limits = problem.n, problem.limits
    stocks = f"{n} stock{'s' if n != 1 else ''}"
    if limits.min_weight > limits.max_weight:
        raise InfeasibleError("The minimum weight per stock is above the maximum")
    if n * limits.max_weight < 1 - TOLERANCE:
        raise InfeasibleError(
            f"{stocks} capped at {_pct(limits.max_weight)} each can hold at most "
            f"{_pct(n * limits.max_weight)} of the money, not 100%. Raise the cap to at least "
            f"{_pct(np.ceil(1e4 / n) / 1e4)} or add stocks"
        )
    if n * limits.min_weight > 1 + TOLERANCE:
        raise InfeasibleError(
            f"{stocks} with at least {_pct(limits.min_weight)} each need "
            f"{_pct(n * limits.min_weight)} of the money, more than 100%"
        )
    if limits.max_sector is not None:
        room = 0.0
        for sector in sorted(set(problem.sectors)):
            members = problem.sectors.count(sector)
            if members * limits.min_weight > limits.max_sector + TOLERANCE:
                raise InfeasibleError(
                    f"{sector}: {members} stocks with at least {_pct(limits.min_weight)} each "
                    f"exceed the sector cap of {_pct(limits.max_sector)}"
                )
            room += min(limits.max_sector, members * limits.max_weight)
        if room < 1 - TOLERANCE:
            count = len(set(problem.sectors))
            raise InfeasibleError(
                f"With a sector cap of {_pct(limits.max_sector)} and a stock cap of "
                f"{_pct(limits.max_weight)}, the {count} sector{'s' if count != 1 else ''} "
                f"can hold at most {_pct(room)} of the money. Raise a cap or add stocks from "
                "other sectors"
            )
    if limits.max_turnover is not None and problem.current is not None:
        needed = minimum_turnover(problem)
        if needed > limits.max_turnover + TOLERANCE:
            raise InfeasibleError(
                f"Today's weights break the other limits, and fixing that means replacing at "
                f"least {_pct(needed)} of the portfolio: more than the turnover limit of "
                f"{_pct(limits.max_turnover)}"
            )


def minimum_turnover(problem: Problem) -> float:
    """The least trading that satisfies every limit other than turnover."""
    if problem.current is None:
        return 0.0
    n = problem.n
    q = np.concatenate([np.zeros(n), np.full(n, 0.5)])
    x = _solve(np.zeros((2 * n, 2 * n)), q, *problem.matrices(None))
    if x is None:
        raise InfeasibleError("No portfolio satisfies all the limits together")
    return max(0.0, float(q @ x))


def _clean(problem: Problem, weights: np.ndarray) -> np.ndarray:
    """Remove solver dust (1e-9 of a stock), then verify every limit on the final weights."""
    limits = problem.limits
    w = np.clip(weights, limits.min_weight, limits.max_weight)
    w[w < TOLERANCE] = 0.0
    w = w / w.sum()
    slack = 10 * TOLERANCE
    ok = w.max() <= limits.max_weight + slack and w.min() >= limits.min_weight - slack
    if limits.max_sector is not None:
        for sector in set(problem.sectors):
            held = sum(v for v, s in zip(w, problem.sectors, strict=True) if s == sector)
            ok = ok and held <= limits.max_sector + slack
    if limits.max_turnover is not None and problem.current is not None:
        ok = ok and turnover(w, problem.current) <= limits.max_turnover + slack
    if not ok:
        raise SolverError("The solver's weights break a limit")
    return np.asarray(w)


def _minimise(
    problem: Problem,
    covariance: np.ndarray,
    linear: np.ndarray,
    *,
    floor: tuple[np.ndarray, float] | None = None,
) -> np.ndarray:
    """min 1/2 w'Sw + linear'w within the limits (optionally with returns'w >= floor)."""
    n = problem.n
    p = np.zeros((2 * n, 2 * n))
    p[:n, :n] = covariance
    a, b, g, h = problem.matrices(problem.limits.max_turnover)
    if floor is not None:
        g = np.vstack([g, np.concatenate([-floor[0], np.zeros(n)])])
        h = np.append(h, -floor[1])
    x = _solve(p, np.concatenate([linear, np.zeros(n)]), a, b, g, h)
    if x is None:
        raise InfeasibleError("No portfolio satisfies all the limits together")
    return _clean(problem, x[:n])


def min_variance(problem: Problem, covariance: np.ndarray) -> np.ndarray:
    return _minimise(problem, covariance, np.zeros(problem.n))


def closest_to(problem: Problem, covariance: np.ndarray, target: np.ndarray) -> np.ndarray:
    """The allowed portfolio that behaves most like `target` (least tracking error)."""
    return _minimise(problem, covariance, -covariance @ target)


def equal_weight(problem: Problem, covariance: np.ndarray) -> np.ndarray:
    """1/N, or the closest allowed portfolio when the limits rule 1/N out."""
    return closest_to(problem, covariance, np.full(problem.n, 1 / problem.n))


def equal_risk_weights(
    covariance: np.ndarray, *, tol: float = 1e-12, max_iter: int = 10_000
) -> np.ndarray:
    """Risk parity without limits: every stock contributes the same share of the volatility.

    Minimises 1/2 x'Sx - (1/n) sum(ln x), whose solution has x_i (Sx)_i = 1/n for all i, by
    solving for one x_i at a time (a quadratic equation) until nothing moves.
    """
    n = len(covariance)
    variances = np.diag(covariance)
    x = 1 / np.sqrt(variances * n)
    for _ in range(max_iter):
        before = x.copy()
        for i in range(n):
            others = covariance[i] @ x - variances[i] * x[i]
            x[i] = (-others + np.sqrt(others**2 + 4 * variances[i] / n)) / (2 * variances[i])
        if np.max(np.abs(x - before) / x) < tol:
            return np.asarray(x / x.sum())
    raise SolverError("Risk parity did not converge")


def risk_parity(problem: Problem, covariance: np.ndarray) -> np.ndarray:
    """Equal risk contributions, or the closest allowed portfolio when limits interfere."""
    return closest_to(problem, covariance, equal_risk_weights(covariance))


def max_return(problem: Problem, expected: np.ndarray) -> np.ndarray:
    return _minimise(problem, np.zeros((problem.n, problem.n)), -expected)


def max_sharpe(
    problem: Problem, covariance: np.ndarray, expected: np.ndarray, risk_free: float
) -> np.ndarray:
    """The highest (return - risk free) / volatility.

    A ratio is not convex, but scaling is free: fix the excess return at 1 and minimise the
    variance of y = k w instead, with k >= 0 scaling every limit along. Then w = y / k.
    """
    n = problem.n
    excess = expected - risk_free
    if float(excess @ max_return(problem, expected)) <= TOLERANCE:
        raise NoExcessReturnError(
            "No allowed portfolio is expected to beat the risk-free rate "
            f"({_pct(risk_free)}), so the Sharpe ratio has no meaningful maximum"
        )
    a, b, g, h = problem.matrices(problem.limits.max_turnover)
    size = 2 * n + 1
    p = np.zeros((size, size))
    p[:n, :n] = covariance
    a_scaled = np.vstack(
        [np.hstack([a, -b[:, None]]), np.concatenate([excess, np.zeros(n + 1)])[None, :]]
    )
    g_scaled = np.vstack([np.hstack([g, -h[:, None]]), np.concatenate([np.zeros(2 * n), [-1.0]])])
    x = _solve(p, np.zeros(size), a_scaled, np.array([0.0, 1.0]), g_scaled, np.zeros(len(h) + 1))
    if x is None or x[-1] <= 0:
        raise SolverError("The maximum-Sharpe problem has no solution")
    return _clean(problem, x[:n] / x[-1])


def efficient_frontier(
    problem: Problem, covariance: np.ndarray, expected: np.ndarray, points: int = 25
) -> list[np.ndarray]:
    """Least-variance portfolios for a ladder of expected returns, lowest risk first."""
    low = min_variance(problem, covariance)
    top = max_return(problem, expected)
    bottom_return, top_return = float(expected @ low), float(expected @ top)
    if top_return - bottom_return < TOLERANCE:
        return [low]
    frontier = [low]
    for target in np.linspace(bottom_return, top_return, points)[1:]:
        # A hair below the target keeps the last rung (a single point) solvable.
        floor = (expected, float(target) - 1e-7)
        frontier.append(_minimise(problem, covariance, np.zeros(problem.n), floor=floor))
    return frontier


def volatility(weights: np.ndarray, covariance: np.ndarray) -> float:
    return float(np.sqrt(weights @ covariance @ weights))


def risk_shares(weights: np.ndarray, covariance: np.ndarray) -> np.ndarray:
    """Share of the portfolio's variance each stock contributes (sums to 1)."""
    contribution = weights * (covariance @ weights)
    return np.asarray(contribution / contribution.sum())


def sector_list(sectors: Sequence[str | None]) -> tuple[str, ...]:
    return tuple(s or "Unclassified" for s in sectors)
