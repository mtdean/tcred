// Shared API response & request types.

export interface Article {
  id: string;
  feed_name: string;
  feed_category: string;
  title: string;
  snippet: string | null;
  url: string;
  published_at: string | null;
  fetched_at: string;
  relevance_score: number | null;
  relevance_tags: string | null;
  is_read: number;
  // 0/1 — on the "saved for later" list.
  is_saved?: number;
  source_type: SourceType;
  // Set when the feed shipped a full body: has_full_text is a 0/1 flag,
  // ai_summary the Claude-written 2-3 sentence summary of that body.
  ai_summary?: string | null;
  has_full_text?: number;
  // Real publisher behind aggregator entries (Google News); null for direct
  // feeds where the feed itself is the publisher.
  publisher?: string | null;
  // Dedup metadata (populated when /api/articles excludes duplicates).
  cluster_id?: string | null;
  duplicate_of?: string | null;
  n_sources?: number;
  other_sources?: string[];
}

export type SourceType =
  | 'bloomberg'
  | 'wsj'
  | 'ft'
  | 'marketwatch'
  | 'cnbc'
  | 'nyt'
  | 'reuters'
  | 'research'      // economist / central-bank research-blog newsletters
  | 'restructuring' // distressed / restructuring credit letters
  | 'street'        // bank / asset-manager / credit-manager research (street_feeds)
  | 'letter'
  | 'news'; // catch-all for aggregator feeds (e.g. Google News queries)

export interface AbsTranche {
  class_name: string;
  rating: string | null;
  wal: number | null;
  benchmark: string | null;
  spread_bps: number | null;
  coupon: number | null;
}

export interface AbsDeal {
  accession_no: string;
  deal_name: string;
  segment: string;
  pricing_date: string;
  url: string;
  tranches: AbsTranche[];
}

export type AbsSeniority = 'senior' | 'mezzanine' | 'junior';

// One observation in a segment+seniority spread-momentum series: the change in
// representative spread vs the prior comparable deal (widening +, tightening −).
export interface AbsMomentumDelta {
  segment: string;
  seniority: AbsSeniority;
  pricing_date: string;
  deal_name: string;
  accession_no: string;
  spread_bps: number;
  prior_spread_bps: number | null;
  delta_bps: number | null;
  zscore: number | null;
}

// One (trust, period, metric) observation from a 10-D distribution report.
export interface TrustPerformanceRow {
  cik: number;
  trust_name: string;
  segment: string;
  period_end: string;
  filed_at: string;
  metric: string;
  value: number;
  url: string;
}

export interface TrustPerformanceLatest {
  trust_name: string;
  cik: number;
  period_end: string;
  url: string;
  segment?: string;
  metrics: Record<string, number>;
}

export interface ArticleListResponse {
  items: Article[];
  offset: number;
  limit: number;
}

// GET /articles/{id}/content — full payload for the in-app reader.
export interface ArticleContent extends Article {
  content_text: string | null;
}

// GET /articles/search — FTS5 result rows; match_snippet wraps hits in [].
export interface ArticleSearchResult extends Article {
  match_snippet: string;
}

export interface ArticleSearchResponse {
  query: string;
  items: ArticleSearchResult[];
}

export interface ArticleParams {
  min_score?: number;
  category?: string;
  // Single slug or comma-separated list (e.g. 'wsj,ft,bloomberg').
  source_type?: string;
  // Triage view: everything, unread only, or the saved-for-later list.
  view?: ArticleView;
  limit?: number;
  offset?: number;
}

export type ArticleView = 'all' | 'unread' | 'saved';

export interface ArticleCounts {
  total: number;
  unread: number;
  saved: number;
}

export interface DigestParams {
  hours_back?: number;
  min_score?: number;
}

export interface FeedHealth {
  feed_name: string;
  url: string;
  last_checked: string | null;
  is_live: number;
  http_status: number | null;
  error_msg: string | null;
  needs_url: number;
  platform: string | null;
}

// Latest run per scheduled job (job_runs table via /api/status `jobs`).
export interface JobRun {
  id: number;
  job_id: string;
  started_at: string;
  ended_at: string | null;
  status: 'running' | 'success' | 'error';
  duration_ms: number | null;
  rows_ingested: number | null;
  error: string | null;
  triggered_by: string;
}

export interface StatusResponse {
  articles: { total: number; scored: number };
  metrics: number;
  edgar_filings: number;
  feeds: { live: number; total: number };
  jobs: JobRun[];
  last_news_refresh: string | null;
  last_market_refresh: string | null;
  last_fred_refresh: string | null;
  last_abs_pricing_refresh: string | null;
  last_abs_424b5_refresh: string | null;
  last_bdc_refresh: string | null;
  last_regulatory_refresh: string | null;
  last_regulatory_score: string | null;
  last_kbra_refresh: string | null;
}

export interface MarketRow {
  ticker: string;
  label: string;
  category: string;
  price: number | null;
  date: string;
  chg_1d: number | null;
  chg_5d: number | null;
  chg_30d: number | null;
}

export interface MetricPoint {
  date: string;
  value: number | null;
}

// ── Macro forecasts (macrobot bundle) ─────────────────────────
export interface MacroForecastRow {
  series_id: string;
  label: string;
  date: string;
  value: number;
}

export interface MacroForecasts {
  macro_forecasts: MacroForecastRow[];
  macro_curve: MacroForecastRow[];
  macro_regime: MacroForecastRow[];
}

export interface MacroViewPathPoint {
  h_m: number;
  ensemble: number | null;
  lo: number | null;
  hi: number | null;
  members: Record<string, number | null>;
  weights: Record<string, number | null>;
}

export interface MacroViewConcept {
  key: string;
  label: string;
  unit: string;
  band_multiplier?: number | null;
  path: MacroViewPathPoint[];
}

export interface MacroViewForwardSegment {
  segment: string;
  start_m: number;
  end_m: number;
  ensemble: number | null;
  lo: number | null;
  hi: number | null;
  members: Record<string, number | null>;
}

export interface MacroViews {
  available: boolean;
  reason?: string;
  asof?: string;
  concepts?: MacroViewConcept[];
  forward_curve?: MacroViewForwardSegment[];
  regime?: {
    labels: Record<string, string | boolean>;
    evidence: Record<string, number | null>;
  };
  credit_view?: {
    stance: string;
    score: number | null;
    n_signals: number;
    rationale: string;
    components: {
      valuation: string;
      loss_cycle: string;
      volatility: string;
      funding: string;
    };
    carry_to_risk?: Record<string, number | null>;
    evidence: Record<string, number | null>;
  };
  scenarios?: {
    name: string;
    label: string;
    stance: string;
    score: number | null;
    rationale: string;
    total_return: Record<string, number | null>;
    d_hy_fair_value_pp?: number | null;
    transmission?: {
      d_policy_bp: number | null;
      d_10y_bp: number | null;
      d_slope_bp: number | null;
      d_unrate_pp: number | null;
      d_hy_oas_pp: number | null;
      d_ig_oas_pp: number | null;
      d_corp_loss_pp: number | null;
      d_consumer_loss_pp: number | null;
    } | null;
    linked?: import('../components/macro/ScenarioChainPanel').LinkedScenario | null;
  }[];
  methodology?: Record<string, {
    label: string;
    explanation: string;
    paper: { cite: string; link: string } | null;
    notebook: string | null;
  }>;
  forecast_skill?: {
    concept: string;
    label: string;
    best_model: string;
    best_rmse: number | null;
    benchmark: string;
    benchmark_rmse: number | null;
    skill_ratio: number | null;
    verdict: string;
    n: number;
  }[];
  credit_total_return?: {
    horizon_m: number;
    indices: Record<string, {
      total_return: number | null;
      carry: number | null;
      rate_pnl: number | null;
      spread_pnl: number | null;
      expected_loss: number | null;
      duration: number | null;
      d_rate_bp: number | null;
      d_spread_bp: number | null;
      breakeven_spread_bp: number | null;
      base_rate?: number | null;
    }>;
  };  floating_rate?: {
    curve_source: string;
    pensford_curve_age_days?: number | null;
    config?: Record<string, number>;
    path: FloatingRatePoint[];
  };  stress_kit?: import('./stressEngine').StressKit;
  abf_playbook?: import('../components/macro/AbfPlaybookPanel').AbfPlaybook;
  consumer_watch?: import('../components/macro/ConsumerWatchPanel').ConsumerWatch;
  consumer_delinquency?: import('../components/macro/ProductDelinquencyPanel').ConsumerDelinquency;
  consumer_spending?: import('../components/macro/SpendingSplitPanel').ConsumerSpending;
  corporate_coverage?: import('../components/private_credit/CoverageBySizePanel').CorporateCoverage;
  cre?: import('../components/private_credit/CommercialRealEstatePanel').CreBlock;
  policy_path?: {
    path: { h: number; point: number; lo: number; hi: number; raw: number | null; rule: number | null }[];
    rule_prescription: number | null;
    rule_gap: number | null;
    market_minus_rule_12m: number | null;
    core_pce_yoy: number | null;
    ugap: number | null;
    lr_inflation: number | null;
    rho: number | null;
  };
  spread_outlook?: {
    valuation_z: number | null;
    indices: Record<string, SpreadOutlookIndex>;
  };
  soft_data?: {
    source: string;
    latest_release: string;
    history: { date: string; credit_stress_z: number; tone_z: number }[];
    top_terms: Record<string, number>;
    quotes: string[];
    filings?: FilingsDistressPoint[] | null;
  };
}

export interface FloatingRatePoint {
  h: number;
  base_rate: number | null;
  coupon: number | null;
  icr_median: number | null;
  icr_median_stress: number | null;
  share_icr_lt_1: number | null;
  share_icr_lt_1_stress: number | null;
  share_icr_lt_1p5: number | null;
  share_icr_lt_1p5_stress: number | null;
}

export interface ForwardCurveData {
  tenors: string[];
  today: Record<string, number | null>;
  six_months_ago: Record<string, number | null>;
  one_year_ago: Record<string, number | null>;
  as_of: {
    today: string | null;
    six_months_ago: string | null;
    one_year_ago: string | null;
  };
}

export interface SofrPoint {
  date: string;
  m1: number | null;
  m3: number | null;
  y1: number | null;
}

export interface DigestResponse {
  date?: string; // YYYY-MM-DD in US/Eastern (present on saved digests)
  session?: 'AM' | 'PM'; // before noon ET / noon+ ET
  summary: string;
  article_count: number;
  hours_back: number;
  min_score: number;
  date_range: { from: string; to: string };
  model: string;
  generated_at: string;
  desk_run_id?: string | null; // written by the analyst desks
  headline?: string | null;
}

// 424B5 new-issue parser (data/abs_parser.py). Richer schema than the FWP
// path: per-tranche ratings, CUSIPs, coupon type, and a treasury-derived
// spread. `parse_confidence` flags rows for the UI to dim or filter.
export interface AbsNewIssue {
  id: string;
  accession_no: string;
  edgar_url: string;
  filing_date: string;

  issuer_name: string | null;
  depositor: string | null;
  servicer: string | null;
  asset_class: string;
  closing_date: string | null;
  cutoff_date: string | null;
  total_deal_size: number | null;
  underwriters: string | null;
  parse_confidence: 'high' | 'medium' | 'low';

  class_name: string;
  principal_amount: number | null;
  coupon_type: 'fixed' | 'floating' | null;
  coupon_rate: number | null;
  floating_index: string | null;
  floating_spread_bps: number | null;
  wal_years: number | null;
  final_payment_date: string | null;
  legal_maturity_date: string | null;
  price_to_public: number | null;
  cusip: string | null;

  rating_sp: string | null;
  rating_moodys: string | null;
  rating_kbra: string | null;
  rating_fitch: string | null;

  benchmark: string | null;
  benchmark_rate: number | null;
  spread_to_benchmark: number | null;
  implied_yield: number | null;
}

export interface AbsNewIssueListResponse {
  items: AbsNewIssue[];
  count: number;
}

export type AbsRatingBucket = 'all' | 'AAA' | 'AA' | 'A' | 'BBB' | 'BB_and_below';
export type AbsSpreadMetric =
  | 'spread_to_benchmark'
  | 'implied_yield'
  | 'floating_spread_bps'
  | 'coupon_rate';

export interface AbsSpreadSeriesPoint {
  week: string;       // 'YYYY-WNN'
  week_start: string; // earliest filing_date in the week
  avg_spread: number | null;
  min_spread: number | null;
  max_spread: number | null;
  n_tranches: number;
}

// Rank of the latest weekly average vs the trailing context window
// (share of weeks at or below the latest value).
export interface AbsSpreadPercentile {
  latest: number;
  rank: number;
  window_days: number;
  n_weeks: number;
}

export interface AbsSpreadSeriesResponse {
  asset_class: string;
  rating_bucket: AbsRatingBucket;
  metric: AbsSpreadMetric;
  series: AbsSpreadSeriesPoint[];
  percentile: AbsSpreadPercentile | null;
}

export interface AbsDealSummaryRow {
  asset_class: string;
  deal_count: number;
  total_volume: number | null;
  avg_spread_bps: number | null;
  earliest: string | null;
  latest: string | null;
}

export interface EdgarFiling {
  accession_no: string;
  company_name: string | null;
  form_type: string | null;
  filed_at: string | null;
  description: string | null;
  url: string | null;
  asset_class: string | null;
  issuance_type: 'debt' | 'equity' | null;
}

export interface EdgarParams {
  limit?: number;
  offset?: number;
  form_type?: string;
  asset_class?: string;
  issuance_type?: 'debt' | 'equity';
}

export interface EdgarFacets {
  form_types: string[];
  asset_classes: string[];
  issuance_types: string[];
}

// ── Phase 7: BDC Portfolio Monitor ───────────────────────────────
export interface BdcWatchEntry {
  cik: string;
  ticker: string;
  name: string;
}

export interface BdcNonaccrualTrendPoint {
  period: string;
  n_bdcs: number;
  /** BDCs that report a non-accrual figure; the average covers only these. */
  n_nonaccrual: number;
  total_nonaccrual_fv: number | null;
  total_fv: number | null;
  avg_nonaccrual_rate: number | null;
  avg_mark_to_cost: number | null;
  avg_wa_rate: number | null;
}

export interface BdcSummaryRow {
  id: string;
  cik: string;
  bdc_name: string;
  period: string;
  adsh: string | null;
  filed: string | null;
  filing_url: string | null;
  total_fair_value: number | null;
  total_cost_basis: number | null;
  nonaccrual_fv: number | null;
  nonaccrual_cost: number | null;
  nonaccrual_rate_fv: number | null;
  nonaccrual_rate_cost: number | null;
  pct_first_lien: number | null;
  pct_second_lien: number | null;
  pct_equity: number | null;
  wa_interest_rate: number | null;
  mark_to_cost: number | null;
  n_holdings: number | null;
  fetched_at: string;
}

export interface BdcAggregateTrendPoint {
  period: string;
  n_bdcs: number;
  total_fv: number | null;
  total_cost: number | null;
  mark_to_cost: number | null;
  wa_interest_rate: number | null;
  pct_first_lien: number | null;
  pct_second_lien: number | null;
  pct_equity: number | null;
}

export interface BdcSectorTrendPoint {
  period: string;
  sector: string;
  n_bdcs: number;
  total_fv: number | null;
  total_cost: number | null;
  mark_to_cost: number | null;
  fv_share: number | null;
}

export interface BdcSectorDetailRow {
  cik: string;
  bdc_name: string;
  fair_value: number | null;
  cost_basis: number | null;
  mark_to_cost: number | null;
  prior_mark: number | null;
  delta_bps: number | null;
}

export interface BdcSectorDetail {
  latest_period: string | null;
  prior_period: string | null;
  sectors: Record<string, BdcSectorDetailRow[]>;
}

export interface ScorecardIndicator {
  id: string;
  label: string;
  unit: string;
  value: number | null;
  date: string;
  trend: 'worsening' | 'improving' | 'flat' | null;
  stress_percentile: number | null;
  source: string;
}

export interface ConsumerScorecard {
  composite_stress: number | null;
  n_indicators: number;
  n_scored: number;
  n_worsening: number;
  indicators: ScorecardIndicator[];
}

export interface EntityPeriodRow {
  period: string;
  n_tranches: number;
  n_bdcs: number;
  cost_basis: number | null;
  fair_value: number | null;
  mark_to_cost: number | null;
  any_nonaccrual: boolean;
}

export interface EntityHolder {
  bdc_name: string;
  investment_type: string | null;
  industry: string | null;
  interest_rate: number | null;
  cost_basis: number | null;
  fair_value: number | null;
  mark_to_cost: number | null;
  is_nonaccrual: number;
}

export interface EntityFiling {
  accession_no: string;
  company_name: string | null;
  form_type: string | null;
  filed_at: string | null;
  description: string | null;
  url: string | null;
  asset_class: string | null;
}

export interface EntityArticle {
  id: string;
  feed_name: string;
  title: string;
  url: string;
  published_at: string | null;
  fetched_at: string | null;
  relevance_score: number | null;
}

export interface EntityLookupResult {
  query: string;
  error?: string;
  holdings_by_period: EntityPeriodRow[];
  latest_period: string | null;
  current_holders: EntityHolder[];
  filings: EntityFiling[];
  articles: EntityArticle[];
  truncated_holdings: boolean;
}

export interface BdcNonaccrualHolding {
  bdc_name: string;
  company_name: string | null;
  industry: string | null;
  investment_type: string | null;
  cost_basis: number | null;
  fair_value: number | null;
  period: string;
}

// ── Phase 7: Regulatory Flow Monitor ─────────────────────────────
export type RegulatoryAgency = 'CFPB' | 'OCC' | 'FDIC' | 'Fed' | 'SEC';
export type RegulatoryActionType =
  | 'RULE'
  | 'PROPOSED_RULE'
  | 'NOTICE'
  | 'PRESS_RELEASE';

export interface RegulatoryAction {
  id: string;
  agency: RegulatoryAgency | string;
  action_type: RegulatoryActionType | string;
  title: string;
  abstract: string | null;
  publication_date: string | null;
  effective_date: string | null;
  comment_close_date: string | null;
  document_number: string | null;
  docket_id: string | null;
  cfr_references: string | null;
  html_url: string | null;
  pdf_url: string | null;
  relevance_score: number | null;
  relevance_tags: string | null;
  fetched_at: string;
}

// ── Phase 7: Fed H.8 Bank Credit Monitor ─────────────────────────
export interface H8MetricPoint {
  date: string;
  value: number | null;
  yoy_pct: number | null;
}

export interface H8SeriesMetrics {
  series_id: string;
  label: string;
  latest_date: string;
  latest_value: number | null;
  wow_change: number | null;
  wow_pct: number | null;
  yoy_pct: number | null;
  ma4w: number | null;
  history: H8MetricPoint[];
}

export interface CreditImpulsePoint {
  date: string;
  total_loans: number;
  qoq_change: number | null;
  credit_impulse: number | null;
}

// ── Phase 7: CLO Stress Monitor ──────────────────────────────────
export interface CloSpreadProxyPoint {
  date: string;
  aaa_series: string;
  mezz_series: string;
  aaa_price: number;
  mezz_price: number;
  price_ratio: number | null;
}

// ── Phase 7: KBRA Presale Parser ─────────────────────────────────
export interface KbraPresale {
  id: string;
  deal_name: string | null;
  issuer: string | null;
  asset_class: string | null;
  closing_date: string | null;
  pdf_filename: string | null;
  base_cdr: number | null;
  base_cpr: number | null;
  base_loss_rate: number | null;
  base_severity: number | null;
  ce_aaa: number | null;
  ce_aa: number | null;
  ce_a: number | null;
  ce_bbb: number | null;
  ce_bb: number | null;
  parse_confidence: 'high' | 'medium' | 'low' | null;
  parsed_at: string | null;
}

// GET /api/sources — pluggable data sources (tcred-data's registry, via the store's source_catalog).
export interface SourcePanel {
  title: string;
  subtitle: string;
  unit: 'pct' | 'plain';
  decimals: number;
  frequency: 'daily' | 'monthly' | 'quarterly';
  series: { series_id: string; name: string }[];
}

export interface DataSource {
  id: string;
  label: string;
  description: string;
  origin: string; // 'builtin' or the plugin file name
  enabled: boolean;
  every_hours: number;
  run_on_startup: boolean;
  manual_refresh: boolean;
  panel: SourcePanel | null;
  last_run: {
    status: string;
    started_at: string;
    rows_ingested: number | null;
    error: string | null;
  } | null;
}

export interface FilingsDistressPoint {
  date: string;
  going_concern_share: number | null;
  going_concern_z: number | null;
  forbearance_z: number | null;
}

export interface SpreadOutlookIndex {
  now: number;
  path: { h: number; median: number; p05: number | null; p16: number | null; p84: number | null; p95: number | null }[];
  fair_value: number | null;
  gap: number | null;
  vol_scale: number | null;
  widen_bp: number;
  prob_widen: number | null;
  tighten_bp: number;
  prob_tighten: number | null;
}

// ── Home: what changed / pins / watchlist hits ─────────
// One series' latest print in context. `z` is the latest one-step change in
// stdevs of that series' own history; `change_kind` says how to phrase it.
export interface SeriesSummary {
  series_id: string;
  label: string;
  category: string;
  date: string;
  value: number;
  prev_date: string | null;
  prev_value: number | null;
  change: number | null;
  pct_change: number | null;
  change_kind: 'bp' | 'pct' | 'abs';
  z: number | null;
  percentile_5y: number | null;
  route: string;
  spark: MetricPoint[];
  first_seen_at?: string;
}

export interface MoverEvent {
  kind: 'abs_deal' | 'trust_10d' | 'bdc_filing';
  date: string;
  title: string;
  detail: string;
  url: string | null;
  route: string | null;
  segment?: string;
}

export interface MoversResponse {
  as_of: string;
  since: string;
  event_since: string;
  metrics: SeriesSummary[];
  events: MoverEvent[];
}

export interface PinsResponse {
  series_ids: string[];
  series: SeriesSummary[];
}

export interface WatchlistHitArticle {
  id: string;
  title: string;
  url: string;
  feed_name: string;
  publisher: string | null;
  published_at: string | null;
  fetched_at: string;
  relevance_score: number | null;
}

export interface WatchlistHit {
  watchlist: { id: string; name: string };
  counts: { articles: number; edgar_filings: number; regulatory_actions: number; total: number };
  unverified: number;
  articles: WatchlistHitArticle[];
  edgar_filings: { accession_no: string; company_name: string; form_type: string; filed_at: string; url: string }[];
  regulatory_actions: { id: string; agency: string; title: string; publication_date: string; html_url: string }[];
}

// Table-level freshness, measured from the data itself (newest record) and
// job_runs (last successful pull).
export interface DatasetFreshness {
  key: string;
  label: string;
  rows: number;
  latest_record: string | null;
  days_since: number | null;
  job_id: string | null;
  last_pull_ok: string | null;
  manual: boolean;
  status: 'fresh' | 'stale' | 'missing';
  note: string | null;
  unscored?: number;
}

// ── Global credit cycle (GET /api/global/overview) ─────────────────────────
export type GlobalMetricGroup = 'buildup' | 'pressure' | 'conditions' | 'quality' | 'context';
/** BIS credit-gap quadrant (build-up only); shown as the credit-gap clock, not the cycle phase. */
export type GlobalPhase = 'late' | 'downturn' | 'recovery' | 'deleveraging';
/** macrobot global_credit_cycle phase (stress-aware): the authoritative cycle phase. */
export type MacrobotPhase = 'recovery' | 'expansion' | 'late-cycle' | 'downturn' | 'repair';

export interface GlobalMetric {
  key: string;
  label: string;
  short: string;
  unit: string;
  freq: 'M' | 'Q';
  group: GlobalMetricGroup;
  orientation: 1 | -1;
  heat: boolean;
  help: string;
  /** Display precision (CISS is a 0-1 index, so 3). */
  decimals?: number;
}

export interface GlobalCell {
  value: number;
  date: string;
  chg_1y: number | null;
  pctl: number | null;
  /** Percentile oriented so 100 = hottest (most late-cycle / stressed). */
  heat: number | null;
  stale: boolean;
  n_obs: number;
}

export interface GlobalCountry {
  code: string;
  name: string;
  region: string;
  cells: Record<string, GlobalCell>;
  buildup: number | null;
  pressure: number | null;
  conditions: number | null;
  quality: number | null;
  cycle: {
    gap: number | null;
    gap_chg_4q: number | null;
    date: string | null;
    phase: GlobalPhase | null;
    macrobot?: { corporate: MacrobotPhase | null; household: MacrobotPhase | null; watch: string | null; note: string | null; as_of: string | null } | null;
  };
  /** Quarterly [date, value] pairs since 2000, per metric key. */
  history: Record<string, [string, number][]>;
}

export interface GlobalSpread {
  id: string;
  label: string;
  region: string;
  value: number;
  date: string;
  chg_3m: number | null;
  chg_1y: number | null;
  pctl_3y: number | null;
  history: [string, number][];
}

export interface GlobalOverview {
  as_of: string | null;
  generated_at: string;
  pctl_since: string;
  metrics: GlobalMetric[];
  countries: GlobalCountry[];
  spreads: GlobalSpread[];
  securitisation: GlobalSecuritisation[];
}

export interface GlobalSecuritisation {
  id: string;
  label: string;
  region: string;
  unit: string;
  kind: 'stock' | 'flow' | 'issuance' | 'collateral' | 'collateral_us';
  freq: 'M' | 'Q';
  value: number;
  date: string;
  chg_1y: number | null;
  history: [string, number][];
}

// ── Analyst desks (GET /api/desks/runs/{id}, briefing snapshot.kind === 'desk_run') ──
export interface DeskEvidence {
  series_id: string;
  kind: 'level' | 'change_1m' | 'change_3m' | 'change_1y' | 'percentile_5y' | 'percentile_since_1990' | 'other';
  value: number | null;
  date: string;
  note: string;
}

export interface DeskMemo {
  headline: string;
  stance: 'improving' | 'stable' | 'deteriorating' | 'mixed';
  conviction: 'low' | 'medium' | 'high';
  summary: string;
  key_points: { point: string; importance: 'high' | 'medium' | 'low'; evidence: DeskEvidence[] }[];
  watch_items: { title: string; severity: 'info' | 'watch' | 'warn'; why: string }[];
  questions_for_other_desks: { desk: string; question: string }[];
}

export interface DeskChecks {
  verified: number;
  mismatch: number;
  unverifiable: number;
  unknown_series: number;
  issues: { point: string; series_id: string; problem?: string; cited?: number; actual?: number; kind?: string }[];
}

export interface DeskMemoEntry {
  desk: string;
  name: string;
  status: 'ok' | 'quiet' | 'error';
  memo: DeskMemo | null;
  checks: DeskChecks | null;
  error: string | null;
}

export interface DeskEvaluation {
  headline: string;
  regime_read: string;
  narrative_md: string;
  watch_items: { title: string; severity: string; why: string; desks: string[]; status?: 'new' | 'continuing' | 'escalated' }[];
  conflicts: { desks: string[]; issue: string; assessment: string }[];
  desk_grades: { desk: string; grade: 'strong' | 'adequate' | 'weak'; note: string }[];
}

export interface DeskRun {
  id: string;
  surface: 'digest' | 'briefing';
  lens: 'daily' | 'period';
  generated_at: string;
  model: string;
  duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  evaluation: DeskEvaluation | null;
  memos: {
    desk_id: string;
    name: string;
    status: 'ok' | 'quiet' | 'error';
    memo: DeskMemo | null;
    checks: DeskChecks | null;
    error: string | null;
  }[];
}
