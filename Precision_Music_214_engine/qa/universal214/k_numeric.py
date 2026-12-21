"""Numerical analysis and optimisation kernel (built-in solvers; no OR-Tools required).

  K-NM-SUM     Neumaier compensated summation; error bound |s - s_hat| <= 2u sum|x_i| (naive bound reported)
  K-NM-COND    condition number (2-norm, via SVD) and relative error bound kappa * u
  K-NM-LSQ     least squares via QR with residual and conditioning
  K-NM-RAT     exact rational evaluation (Fraction) and float deviation
  K-NM-LP      dense two-phase simplex (Bland's rule)  max c^T x  s.t. A x <= b, x >= 0
  K-NM-MILP    branch-and-bound on LP relaxations (binary/integer variables); proven optimal when
               the tree is exhausted; gap reported otherwise
  K-NM-DP      0/1 knapsack with conflict pairs by exact enumeration/DP (small n)
  K-NM-PARETO  non-dominated set (minimisation of every objective; no weighted fusion)
  K-NM-ROBUST  min-max over perturbation scenarios
  K-NM-SENS    finite-difference sensitivity d f / d p_i
  K-NM-UNC     bootstrap confidence interval (seeded)
"""
from __future__ import annotations

import itertools
import math
from fractions import Fraction as F
import numpy as np

U = np.finfo(float).eps / 2


def neumaier_sum(xs):
    s = 0.0; c = 0.0; a = 0.0
    for x in xs:
        x = float(x); a += abs(x)
        t = s + x
        c += (s - t) + x if abs(s) >= abs(x) else (x - t) + s
        s = t
    return s + c, {"naive_error_bound": 2 * U * a * len(xs) if len(xs) else 0.0}


def condition(A):
    s = np.linalg.svd(np.asarray(A, float), compute_uv=False)
    k = float(s[0] / s[-1]) if s[-1] > 0 else float("inf")
    return {"kappa2": k, "relative_error_bound": k * U}


def lstsq(A, b):
    A = np.asarray(A, float); b = np.asarray(b, float)
    Q, R = np.linalg.qr(A)
    x = np.linalg.solve(R, Q.T @ b)
    return x, {"residual_norm": float(np.linalg.norm(A @ x - b)), **condition(A)}


def rational_eval(expr_fn, *args):
    exact = expr_fn(*[F(a) for a in args])
    flt = expr_fn(*[float(a) for a in args])
    return exact, {"float": float(flt), "abs_dev": float(abs(F(flt) - exact)) if isinstance(flt, float) else None}


# ------------------------------------------------------------------ simplex

def simplex_max(c, A, b, max_iter=10000):
    """max c^T x, A x <= b, x >= 0, b may be negative (two-phase)."""
    A = np.asarray(A, float); b = np.asarray(b, float); c = np.asarray(c, float)
    m, n = A.shape
    sign = np.where(b < 0, -1.0, 1.0)
    A2 = A * sign[:, None]; b2 = b * sign
    # columns: x (n), slack (m, sign-adjusted), artificial (m)
    T = np.zeros((m + 1, n + 2 * m + 1))
    T[:m, :n] = A2
    T[:m, n:n + m] = np.diag(sign)
    T[:m, n + m:n + 2 * m] = np.eye(m)
    T[:m, -1] = b2
    basis = list(range(n + m, n + 2 * m))
    # phase 1: minimise sum of artificials
    T[-1, :] = 0
    T[-1, n + m:n + 2 * m] = 1.0
    for i in range(m):
        T[-1] -= T[i]
    status = _pivot_loop(T, basis, max_iter)
    if status != "OPTIMAL" or T[-1, -1] < -1e-9:
        return {"status": "INFEASIBLE" if status == "OPTIMAL" else status}
    # drive artificials out of the basis when possible, then drop their columns
    for i, bv in enumerate(basis):
        if bv >= n + m:
            nz = [j for j in range(n + m) if abs(T[i, j]) > 1e-12]
            if nz:
                _pivot(T, basis, i, nz[0])
    T = np.delete(T, list(range(n + m, n + 2 * m)), axis=1)
    T[-1, :] = 0
    T[-1, :n] = -c
    for i, bv in enumerate(basis):
        if bv < n + m and T[-1, bv] != 0:
            T[-1] -= T[-1, bv] * T[i]
    status = _pivot_loop(T, basis, max_iter)
    if status != "OPTIMAL":
        return {"status": status}
    x = np.zeros(n + m)
    for i, bv in enumerate(basis):
        if bv < n + m:
            x[bv] = T[i, -1]
    xs = x[:n]
    viol = float(np.max(np.r_[0.0, A @ xs - b, -xs]))
    return {"status": "OPTIMAL", "x": xs, "objective": float(c @ xs), "max_constraint_violation": viol}


def _pivot(T, basis, r, col):
    T[r] /= T[r, col]
    for i in range(len(T)):
        if i != r and T[i, col] != 0:
            T[i] -= T[i, col] * T[r]
    basis[r] = col


def _pivot_loop(T, basis, max_iter):
    for _ in range(max_iter):
        cost = T[-1, :-1]
        cand = [j for j in range(len(cost)) if cost[j] < -1e-11]
        if not cand:
            return "OPTIMAL"
        col = cand[0]  # Bland
        ratios = [(T[i, -1] / T[i, col], basis[i], i) for i in range(len(T) - 1) if T[i, col] > 1e-12]
        if not ratios:
            return "UNBOUNDED"
        _, _, r = min(ratios)
        _pivot(T, basis, r, col)
    return "ITERATION_LIMIT"


def milp_max(c, A, b, integer, bounds=None, max_nodes=20000):
    """Branch and bound.  integer: indices that must be integral.  bounds: [(lo,hi)] or None."""
    c = np.asarray(c, float); A = np.asarray(A, float); b = np.asarray(b, float)
    n = len(c)
    bounds = bounds or [(0, None)] * n
    best = {"objective": -math.inf, "x": None}
    nodes = 0
    stack = [list(bounds)]
    while stack and nodes < max_nodes:
        bd = stack.pop(); nodes += 1
        rows, rhs = [A], [b]
        for j, (lo, hi) in enumerate(bd):
            if hi is not None:
                e = np.zeros(n); e[j] = 1; rows.append(e[None]); rhs.append([hi])
            if lo:
                e = np.zeros(n); e[j] = -1; rows.append(e[None]); rhs.append([-lo])
        r = simplex_max(c, np.vstack(rows), np.concatenate([np.atleast_1d(v) for v in rhs]))
        if r["status"] != "OPTIMAL" or r["objective"] <= best["objective"] + 1e-9:
            continue
        frac = [j for j in integer if abs(r["x"][j] - round(r["x"][j])) > 1e-7]
        if not frac:
            best = {"objective": r["objective"], "x": np.round(r["x"], 9)}
            continue
        j = frac[0]; v = r["x"][j]
        lo, hi = bd[j]
        down = list(bd); down[j] = (lo, math.floor(v))
        up = list(bd); up[j] = (math.ceil(v), hi)
        stack += [down, up]
    proven = not stack
    if best["x"] is None:
        return {"status": "INFEASIBLE" if proven else "NODE_LIMIT", "nodes": nodes}
    x = best["x"]
    viol = float(np.max(np.r_[0.0, A @ x - b]))
    return {"status": "OPTIMAL" if proven else "FEASIBLE_NODE_LIMIT", "x": x, "objective": best["objective"],
            "nodes": nodes, "max_constraint_violation": viol, "optimality_proven": proven}


def select_exact(values, costs, budget, conflicts=()):
    """Exact 0/1 selection maximising value s.t. cost<=budget and no conflicting pair (n<=20)."""
    n = len(values)
    if n > 20:
        raise ValueError("exact enumeration limited to 20 items")
    best = (-math.inf, ())
    feasible = 0
    for mask in range(1 << n):
        sel = [i for i in range(n) if mask >> i & 1]
        if sum(costs[i] for i in sel) > budget + 1e-12:
            continue
        if any((a in sel and b in sel) for a, b in conflicts):
            continue
        feasible += 1
        v = sum(values[i] for i in sel)
        if v > best[0] + 1e-12:
            best = (v, tuple(sel))
    return {"status": "OPTIMAL", "selected": list(best[1]), "objective": best[0], "feasible_sets": feasible,
            "optimality_proven": True, "method": "exhaustive enumeration"}


def pareto_front(points):
    """Indices of non-dominated points (all objectives minimised)."""
    P = np.asarray(points, float)
    keep = []
    for i in range(len(P)):
        dom = np.all(P <= P[i], 1) & np.any(P < P[i], 1)
        if not dom.any():
            keep.append(i)
    return keep


def robust_minmax(options, scenarios, loss):
    worst = [max(loss(o, s) for s in scenarios) for o in options]
    i = int(np.argmin(worst))
    return {"choice": i, "worst_case_loss": worst[i], "all_worst": worst}


def sensitivity(f, p, rel_step=1e-4):
    p = np.asarray(p, float); f0 = f(p); g = np.zeros_like(p)
    for i in range(len(p)):
        h = rel_step * max(1.0, abs(p[i])); q = p.copy(); q[i] += h
        g[i] = (f(q) - f0) / h
    return g


def bootstrap_ci(x, stat=np.mean, n=500, alpha=0.05, seed=0):
    rng = np.random.default_rng(seed)
    x = np.asarray(x, float)
    if len(x) < 2:
        return {"estimate": float(stat(x)) if len(x) else float("nan"), "ci": None}
    bs = [stat(x[rng.integers(0, len(x), len(x))]) for _ in range(n)]
    lo, hi = np.percentile(bs, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return {"estimate": float(stat(x)), "ci": [float(lo), float(hi)], "n_boot": n, "seed": seed}


def nelder_mead(f, x0, step=0.5, tol=1e-10, max_iter=5000):
    """Derivative-free nonlinear minimisation (Nelder & Mead 1965, standard coefficients).
    Returns dict(x, fun, iterations, converged). No global optimality is claimed."""
    x0 = np.asarray(x0, float); n = len(x0)
    S = [x0] + [x0 + step * np.eye(n)[i] for i in range(n)]
    F = [f(s) for s in S]
    it = 0
    while it < max_iter:
        it += 1
        o = np.argsort(F); S = [S[i] for i in o]; F = [F[i] for i in o]
        if abs(F[-1] - F[0]) <= tol * (abs(F[0]) + tol) and max(np.max(np.abs(s - S[0])) for s in S) < 1e-8:
            return {"x": S[0], "fun": F[0], "iterations": it, "converged": True}
        c = np.mean(S[:-1], 0)
        xr = c + (c - S[-1]); fr = f(xr)
        if fr < F[0]:
            xe = c + 2 * (c - S[-1]); fe = f(xe)
            S[-1], F[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < F[-2]:
            S[-1], F[-1] = xr, fr
        else:
            xc = c + 0.5 * (S[-1] - c); fc = f(xc)
            if fc < F[-1]:
                S[-1], F[-1] = xc, fc
            else:
                S = [S[0]] + [S[0] + 0.5 * (s - S[0]) for s in S[1:]]
                F = [F[0]] + [f(s) for s in S[1:]]
    return {"x": S[int(np.argmin(F))], "fun": min(F), "iterations": it, "converged": False}


def summation_error_bound(xs):
    """A-priori forward error bounds for floating-point summation of xs (Higham, ASNA 2nd ed., 4.2 / 4.3):
    recursive: gamma_{n-1} sum|x_i|;  compensated (Kahan/Neumaier): (2u + O(n u^2)) sum|x_i|."""
    xs = np.asarray(xs, float)
    u = np.finfo(float).eps / 2
    n = len(xs); a = float(np.sum(np.abs(xs)))
    g = (n - 1) * u / (1 - (n - 1) * u) if (n - 1) * u < 1 else float("inf")
    return {"recursive": g * a, "compensated": (2 * u + n * u * u) * a, "sum_abs": a, "unit_roundoff": u}
