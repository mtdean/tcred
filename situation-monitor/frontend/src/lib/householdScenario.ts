// Household Squeeze scenarios: which shock the tab's delinquency and spending panels apply.
//
// Both macrobot models are linear in their drivers and publish their coefficients, so any scenario is
// a weighted sum: delinquency Δflow = Σ beta_d_x · shock_x (products whose fit isn't reliable stay at
// baseline; the flow can't go below 0), spending Δ% = beta_u · Δu + beta_rw · Δreal-wage. The same
// rules macrobot uses for its default stress, so "Moderate" reproduces the published numbers exactly.
// Stress Lab presets go through the Stress Lab engine first, so the two pages agree on what a
// "recession" means for unemployment, real wages and collateral prices.

import type { DelinquencySensitivity, DelinquencyStress } from '../components/macro/ProductDelinquencyPanel';
import type { SpendingSensitivity, SpendingStress } from '../components/macro/SpendingSplitPanel';
import { stressResponse, type StressKit } from './stressEngine';

/** 4-quarter moves: unemployment (pp), real wages, home prices, used-car prices (%). */
export interface HouseholdShock { d_u: number; d_rw: number; d_hpi: number; d_car: number }

export interface HouseholdScenario {
  key: string;
  label: string;
  /** Where the numbers come from, shown under the picker. */
  note: string;
  shock: HouseholdShock;
}

const FIXED: HouseholdScenario[] = [
  { key: 'mild', label: 'Mild slowdown', note: 'a soft patch: smaller than any post-war recession',
    shock: { d_u: 1, d_rw: -1, d_hpi: -3, d_car: -5 } },
  { key: 'moderate', label: 'Moderate recession (model default)', note: 'about 1990-91 or 2001 for jobs; milder for house prices',
    shock: { d_u: 2, d_rw: -2, d_hpi: -10, d_car: -10 } },
  { key: 'severe', label: 'Severe, GFC-like', note: 'roughly 2008-09 over one year: jobs, house prices and used cars all fall hard',
    shock: { d_u: 5, d_rw: -3, d_hpi: -20, d_car: -15 } },
];

export function householdScenarios(kit: StressKit | null | undefined, modelDefault?: Record<string, number>): HouseholdScenario[] {
  const fixed = FIXED.map((s) => (s.key === 'moderate' && modelDefault
    ? { ...s, shock: { d_u: modelDefault.d_u ?? 0, d_rw: modelDefault.d_rw ?? 0, d_hpi: modelDefault.d_hpi ?? 0, d_car: modelDefault.d_car ?? 0 } }
    : s));
  if (!kit?.presets?.length) return fixed;
  const fromLab = kit.presets
    .filter((p) => p.name !== 'baseline')
    .map((p) => {
      const h = stressResponse(kit, p.inputs).household;
      return {
        key: `lab:${p.name}`,
        label: `Stress Lab: ${p.label}`,
        note: 'run through the Stress Lab engine (Fed reaction, inflation effect on real wages included)',
        shock: { d_u: h.unrate_pp, d_rw: h.real_wage_pct, d_hpi: h.home_price_pct, d_car: h.used_car_pct },
      };
    });
  return [...fixed, ...fromLab];
}

export function describeShock(s: HouseholdShock): string {
  const f = (x: number, unit: string) => `${x >= 0 ? '+' : ''}${Number.isInteger(x) ? x : x.toFixed(1)}${unit}`;
  return `unemployment ${f(s.d_u, 'pp')} · real wages ${f(s.d_rw, '%')} · home prices ${f(s.d_hpi, '%')} · used cars ${f(s.d_car, '%')}`;
}

export function stressDelinquency(sens: (DelinquencySensitivity & { usable?: boolean; beta_d_hpi?: number | null; beta_d_car?: number | null })[],
  s: HouseholdShock): DelinquencyStress[] {
  return sens.map((r) => {
    const usable = r.usable !== false;
    const pp = usable
      ? (r.beta_d_u ?? 0) * s.d_u + (r.beta_d_rw ?? 0) * s.d_rw + (r.beta_d_hpi ?? 0) * s.d_hpi + (r.beta_d_car ?? 0) * s.d_car
      : 0;
    return {
      product: r.product, stage: r.stage, label: r.label, level: r.level, usable,
      change_pp: pp, stressed: Math.max(r.level + pp, 0),
      change_rel_pct: r.level > 0 ? (100 * pp) / r.level : null,
    };
  }).sort((a, b) => (a.stage === b.stage ? (b.change_rel_pct ?? -Infinity) - (a.change_rel_pct ?? -Infinity) : a.stage < b.stage ? -1 : 1));
}

export function stressSpending(sens: SpendingSensitivity[], s: HouseholdShock): SpendingStress[] {
  return sens.map((r) => ({
    key: r.key, label: r.label, group: r.group, is_group: r.is_group,
    change_pct: (r.beta_u ?? 0) * s.d_u + (r.beta_rw ?? 0) * s.d_rw,
  })).sort((a, b) => a.change_pct - b.change_pct);
}
