"""GDP-at-Risk: conditional quantiles of future GDP growth (Adrian-Boyarchenko-Giannone 2019).

Reproduces: Adrian, T., Boyarchenko, N., & Giannone, D. (2019). "Vulnerable
Growth." *AER* 109(4), 1263-1289. See
`knowledge/papers/adrian-boyarchenko-giannone-2019.md`.

Quantile regressions of h-quarter-ahead average annualized real GDP growth on a
constant, current GDP growth, and the NFCI — "Q_{yt|xt}(τ) = xt βτ" — with one
slope per quantile, which is where the paper's asymmetry lives: "The estimated
lower quantiles of the distribution of GDP growth exhibit strong variation as a
function of ﬁnancial conditions, while the upper quantiles are stable over
time." The headline output is the conditional 5th percentile — GDP-at-Risk —
the 1-in-20 bad outcome implied by today's financial conditions: an event
*severity* companion to the recession-probability ensemble's event likelihood.

Reproduction target (offline, per the paper note): on a synthetic
location-scale DGP `y = α + βx + (1 + γx)σε` the population quantile slope is
`β + γσ z_τ`; the IRLS quantile regression must recover the τ=0.05 and τ=0.95
slopes within ±0.15 (n = 2000), reproducing the steeper-lower-tail pattern.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.estimation import norm_cdf, quantile_regression
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Adrian, Boyarchenko, Giannone",
    year=2019,
    title="Vulnerable Growth",
    link="https://doi.org/10.1257/aer.20161923",
)


@dataclass(frozen=True)
class GDPatRiskConfig(ModelConfig):
    """Assumptions / params of the ABG quantile-regression model."""

    quantiles: tuple[float, ...] = (0.05, 0.25, 0.50, 0.75, 0.95)
    horizons_q: tuple[int, ...] = (1, 4)       # quarters ahead (avg growth over horizon)
    gdp_series: str = "GDPC1"
    nfci_series: str = "NFCI"
    sample_start: date = date(1973, 1, 1)      # NFCI begins January 1973 (ABG §2)
    # reproduce(): max |QR slope − analytic slope| at τ ∈ {0.05, 0.95}
    repro_tolerance: float = 0.15


@dataclass
class GARFit:
    """Per-(horizon, quantile) coefficient vectors + diagnostics."""

    betas: dict[tuple[int, float], np.ndarray]   # (h, τ) → [const, g_t, nfci_t]
    latest_x: np.ndarray                          # [1, g_T, nfci_T]
    latest_date: pd.Timestamp
    q_paths: pd.DataFrame = field(default_factory=pd.DataFrame)  # fitted Q05/Q95 paths (h=4)
    uncond_quantiles: dict[int, dict[float, float]] = field(default_factory=dict)
    n_obs: int = 0


class GDPatRiskModel(MacroModel):
    """ABG vulnerable-growth quantile regressions on (GDP growth, NFCI)."""

    model_id = "gdp_at_risk"
    paper = PAPER
    config: GDPatRiskConfig

    def __init__(self, config: GDPatRiskConfig | None = None) -> None:
        self.config: GDPatRiskConfig = config or GDPatRiskConfig()
        self._fit: GARFit | None = None

    # --- data ----------------------------------------------------------------------

    def required_series(self) -> list[str]:
        return [self.config.gdp_series, self.config.nfci_series]

    @classmethod
    def from_fred(
        cls,
        config: GDPatRiskConfig | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> GDPatRiskModel:
        """Quarterly panel: annualized real GDP growth + quarterly-average NFCI."""
        from macrobot.data.fred import FredSource

        cfg = config or GDPatRiskConfig()
        fred = FredSource()
        fetch: dict[str, date] = {"start": start or cfg.sample_start}
        if end is not None:
            fetch["end"] = end
        gdp = fred.get_series(cfg.gdp_series, **fetch).values.resample("QE").last()
        g = 400.0 * np.log(gdp.astype(float)).diff()          # annualized %/yr
        nfci = (fred.get_series(cfg.nfci_series, **fetch).values.astype(float)
                .resample("QE").mean())
        frame = pd.DataFrame({"g": g, "nfci": nfci}).dropna()
        return cls(cfg).fit(Panel(frame=frame, source="fred"))

    # --- estimation ------------------------------------------------------------------

    def fit(self, data: Panel) -> GDPatRiskModel:
        """`data.frame` columns: `g` (annualized GDP growth, %) and `nfci`."""
        cfg = self.config
        df = data.frame.dropna().sort_index()
        g = df["g"].to_numpy(dtype=float)
        nfci = df["nfci"].to_numpy(dtype=float)
        T = len(df)

        betas: dict[tuple[int, float], np.ndarray] = {}
        q_paths: dict[str, pd.Series] = {}
        uncond: dict[int, dict[float, float]] = {}
        for h in cfg.horizons_q:
            # y_{t,h} = average growth over the next h quarters (ABG dependent var).
            fwd = np.array([g[t + 1: t + 1 + h].mean() for t in range(T - h)])
            X = np.column_stack([np.ones(T - h), g[: T - h], nfci[: T - h]])
            for tau in cfg.quantiles:
                betas[(h, tau)] = quantile_regression(X, fwd, tau)
            uncond[h] = {tau: float(np.quantile(fwd, tau)) for tau in cfg.quantiles}
            if h == max(cfg.horizons_q):
                idx = df.index[: T - h]
                for tau in (min(cfg.quantiles), max(cfg.quantiles)):
                    q_paths[f"q{int(tau * 100):02d}"] = pd.Series(
                        X @ betas[(h, tau)], index=idx)

        self._fit = GARFit(
            betas=betas,
            latest_x=np.array([1.0, g[-1], nfci[-1]]),
            latest_date=df.index[-1],
            q_paths=pd.DataFrame(q_paths),
            uncond_quantiles=uncond,
            n_obs=T,
        )
        return self

    def _require_fit(self) -> GARFit:
        if self._fit is None:
            raise RuntimeError("Model is not fitted. Call fit() first.")
        return self._fit

    # --- outputs ---------------------------------------------------------------------

    def forecast(self, horizon: int | None = None) -> Forecast:
        """Conditional growth quantiles at the latest observed conditions:
        `gar_h{h}_q{ττ}` rows (annualized %, horizon in quarters). Per-horizon
        quantiles are re-sorted to kill any quantile-crossing from finite
        samples. `horizon` is accepted for interface uniformity; the horizons
        come from config."""
        f = self._require_fit()
        cfg = self.config
        rows: list[dict] = []
        for h in cfg.horizons_q:
            vals = {tau: float(f.latest_x @ f.betas[(h, tau)]) for tau in cfg.quantiles}
            sorted_vals = np.sort(list(vals.values()))
            for tau, v in zip(sorted(vals), sorted_vals, strict=True):
                rows.append({
                    "variable": f"gar_h{h}_q{int(tau * 100):02d}", "horizon": h,
                    "point": float(v), "lower": np.nan, "upper": np.nan,
                })
            # ABG step 2: skew-t density → expected shortfall + shape.
            try:
                dens = self.density(h)
                rows.append({"variable": f"gar_h{h}_es05", "horizon": h,
                             "point": dens["es05"], "lower": np.nan, "upper": np.nan})
                rows.append({"variable": f"gar_h{h}_skew", "horizon": h,
                             "point": dens["alpha"], "lower": np.nan, "upper": np.nan})
                ent = self.entropy(h)
                rows.append({"variable": f"gar_h{h}_entropy_down", "horizon": h,
                             "point": ent["entropy_down"],
                             "lower": np.nan, "upper": np.nan})
                rows.append({"variable": f"gar_h{h}_entropy_up", "horizon": h,
                             "point": ent["entropy_up"],
                             "lower": np.nan, "upper": np.nan})
            except Exception:
                pass  # density layer is additive; quantile rows always emit
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    # --- skew-t density + tail measures (ABG step 2) -----------------------------------

    @staticmethod
    def _skew_t_pdf_grid(alpha: float, nu: float,
                         grid: np.ndarray) -> np.ndarray:
        """Azzalini skew-t density on a standardized grid."""
        from scipy import stats

        return (2.0 * stats.t.pdf(grid, nu)
                * stats.t.cdf(alpha * grid * np.sqrt((nu + 1.0) / (nu + grid ** 2)),
                              nu + 1.0))

    @staticmethod
    def _fit_skew_t(quantiles: dict[float, float]) -> tuple[float, float, float, float]:
        """Fit the Azzalini-Capitanio skewed-t (μ, σ, α, ν) to fitted quantiles by
        minimizing Σ (F_skewt(q̂_τ) − τ)² — ABG's 'interpolating between the
        estimated quantiles using the skewed t-distribution'. scipy is imported
        lazily (same convention as the gensys solver)."""
        from scipy import optimize, stats

        taus = np.array(sorted(quantiles))
        qs = np.array([quantiles[t] for t in taus])

        def cdf(y: np.ndarray, mu: float, sig: float, alpha: float, nu: float) -> np.ndarray:
            z = (np.asarray(y) - mu) / sig
            # Azzalini skew-t CDF via numerical integration of the density.
            grid = np.linspace(-12.0, 12.0, 1201)
            pdf = (2.0 * stats.t.pdf(grid, nu)
                   * stats.t.cdf(alpha * grid * np.sqrt((nu + 1.0) / (nu + grid ** 2)),
                                 nu + 1.0))
            c = np.cumsum(pdf) * (grid[1] - grid[0])
            c /= c[-1]
            return np.interp(z, grid, c)

        def loss(params: np.ndarray) -> float:
            mu, log_sig, alpha, log_nu = params
            sig, nu = np.exp(log_sig), 2.1 + np.exp(log_nu)
            return float(((cdf(qs, mu, sig, alpha, nu) - taus) ** 2).sum())

        med = quantiles[0.5] if 0.5 in quantiles else float(np.median(qs))
        spread = max(qs.max() - qs.min(), 1e-3)
        res = optimize.minimize(
            loss, x0=np.array([med, np.log(spread / 3.0), 0.0, np.log(10.0)]),
            method="Nelder-Mead", options={"maxiter": 2000, "xatol": 1e-6, "fatol": 1e-10},
        )
        mu, log_sig, alpha, log_nu = res.x
        return float(mu), float(np.exp(log_sig)), float(alpha), float(2.1 + np.exp(log_nu))

    @staticmethod
    def _expected_shortfall(
        mu: float, sig: float, alpha: float, nu: float, pi: float = 0.05,
    ) -> float:
        """E[y | y ≤ Q_π] under the fitted skew-t, by numeric integration."""
        from scipy import stats

        grid = np.linspace(-12.0, 12.0, 4001)
        pdf = (2.0 * stats.t.pdf(grid, nu)
               * stats.t.cdf(alpha * grid * np.sqrt((nu + 1.0) / (nu + grid ** 2)),
                             nu + 1.0))
        c = np.cumsum(pdf) * (grid[1] - grid[0])
        c /= c[-1]
        q_pi = np.interp(pi, c, grid)
        mask = grid <= q_pi
        tail_mass = np.trapezoid(pdf[mask], grid[mask])
        es_z = np.trapezoid(grid[mask] * pdf[mask], grid[mask]) / max(tail_mass, 1e-12)
        return float(mu + sig * es_z)

    def entropy(self, h: int) -> dict[str, float]:
        """ABG downside/upside entropy: extra probability mass the *conditional*
        distribution places on bad (good) outcomes relative to the
        *unconditional* one — L_D = −∫_{y<med} (log g(y) − log f(y)) f(y) dy
        (and L_U above the conditional median). Positive L_D = today's
        conditions imply more downside risk than the historical norm."""
        cond = self.density(h)
        f = self._require_fit()
        gu = self._fit_skew_t(f.uncond_quantiles[h])

        # Common y-grid spanning both distributions.
        lo = min(cond["mu"] - 8 * cond["sigma"], gu[0] - 8 * gu[1])
        hi = max(cond["mu"] + 8 * cond["sigma"], gu[0] + 8 * gu[1])
        y = np.linspace(lo, hi, 4001)

        def pdf(mu: float, sig: float, alpha: float, nu: float) -> np.ndarray:
            z = (y - mu) / sig
            p = self._skew_t_pdf_grid(alpha, nu, z) / sig
            return np.maximum(p, 1e-300)

        f_cond = pdf(cond["mu"], cond["sigma"], cond["alpha"], cond["nu"])
        f_cond = f_cond / np.trapezoid(f_cond, y)
        g_unc = pdf(*gu)
        g_unc = g_unc / np.trapezoid(g_unc, y)

        # Conditional median as the split point.
        cdf = np.cumsum(f_cond) * (y[1] - y[0])
        med = float(np.interp(0.5, cdf / cdf[-1], y))
        below = y <= med
        integrand = (np.log(g_unc) - np.log(f_cond)) * f_cond
        l_down = -float(np.trapezoid(integrand[below], y[below]))
        l_up = -float(np.trapezoid(integrand[~below], y[~below]))
        return {"entropy_down": l_down, "entropy_up": l_up, "median": med}

    def density(self, h: int) -> dict[str, float]:
        """Fitted skew-t parameters + ES(5%) for horizon `h` at current conditions."""
        f = self._require_fit()
        cfg = self.config
        qvals = {tau: float(f.latest_x @ f.betas[(h, tau)]) for tau in cfg.quantiles}
        # Enforce monotone quantiles before fitting (finite-sample crossing guard).
        sorted_v = np.sort(list(qvals.values()))
        qvals = dict(zip(sorted(qvals), sorted_v, strict=True))
        mu, sig, alpha, nu = self._fit_skew_t(qvals)
        return {
            "mu": mu, "sigma": sig, "alpha": alpha, "nu": nu,
            "es05": self._expected_shortfall(mu, sig, alpha, nu, 0.05),
        }

    # --- reproduction ------------------------------------------------------------------

    def reproduce(self) -> ReproReport:
        """Synthetic location-scale check: `y = α + βx + (1 + γx)σε` gives
        population quantile slope `β + γσ z_τ`; the QR estimates at τ = 0.05 and
        0.95 must match the analytic slopes, reproducing ABG's
        steeper-lower-tail asymmetry."""
        cfg = self.config
        rng = np.random.default_rng(cfg.seed)
        n, alpha, beta, gamma, sigma = 2000, 2.0, 0.5, -0.3, 1.0
        x = np.clip(rng.standard_normal(n), -2.5, 2.5)
        y = alpha + beta * x + (1.0 + gamma * x) * sigma * rng.standard_normal(n)
        X = np.column_stack([np.ones(n), x])

        def z(tau: float) -> float:                    # standard-normal quantile
            lo, hi = -10.0, 10.0
            for _ in range(80):
                mid = 0.5 * (lo + hi)
                if float(norm_cdf(np.array(mid))) < tau:
                    lo = mid
                else:
                    hi = mid
            return 0.5 * (lo + hi)

        errs = []
        for tau in (0.05, 0.95):
            slope_hat = quantile_regression(X, y, tau)[1]
            slope_true = beta + gamma * sigma * z(tau)
            errs.append(abs(slope_hat - slope_true))
        return ReproReport(
            target="ABG location-scale: QR slope vs analytic β+γσz_τ at τ=.05/.95",
            achieved=float(max(errs)),
            expected=0.0,
            tolerance=cfg.repro_tolerance,
        )
