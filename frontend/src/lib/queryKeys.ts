// Centralized React Query keys so invalidation stays consistent.

export const qk = {
  status: ['status'] as const,
  digests: ['digests'] as const,
  feedHealth: ['feed-health'] as const,
  articles: (params: Record<string, unknown>) => ['articles', params] as const,
  marketSnapshot: ['market', 'snapshot'] as const,
  marketHistory: (ticker: string) => ['market', 'history', ticker] as const,
  fredLatest: ['fred', 'latest'] as const,
  sources: ['sources'] as const,
  fredHistory: (seriesId: string) => ['fred', 'history', seriesId] as const,
  forwardCurve: ['fred', 'forward-curve'] as const,
  sofr: ['fred', 'sofr'] as const,
  edgarFilings: (limit: number) => ['edgar', 'filings', limit] as const,
  edgarFeed: (params: Record<string, unknown>) => ['edgar-feed', params] as const,
  edgarFacets: ['edgar', 'facets'] as const,
  absPricing: (segment: string) => ['abs', 'pricing', segment] as const,
  absMomentumDeltas: ['abs', 'momentum-deltas'] as const,
  absNewIssues: (params: Record<string, unknown>) => ['abs', 'new-issues', params] as const,
  absSpreadSeries: (params: Record<string, unknown>) =>
    ['abs', 'spread-series', params] as const,
  absDealSummary: (daysBack: number) => ['abs', 'deal-summary', daysBack] as const,
  trustPerformance: (metric: string, segment: string) =>
    ['trust-performance', metric, segment] as const,
  trustPerformanceLatest: (segment: string) =>
    ['trust-performance', 'latest', segment] as const,
  deals: ['deals'] as const,

  // Phase 7
  bdcWatchList: ['bdc', 'watch-list'] as const,
  bdcNonaccrualTrend: ['bdc', 'nonaccrual-trend'] as const,
  bdcAggregateTrend: ['bdc', 'aggregate-trend'] as const,
  bdcLatestPerBdc: ['bdc', 'latest-per-bdc'] as const,
  bdcNonaccruals: (limit: number) => ['bdc', 'nonaccruals', limit] as const,
  bdcSectorTrend: ['bdc', 'sector-trend'] as const,
  bdcSectorDetail: ['bdc', 'sector-detail'] as const,
  regulatoryActions: (params: Record<string, unknown>) =>
    ['regulatory', 'actions', params] as const,
  h8Metrics: ['h8', 'metrics'] as const,
  h8CreditImpulse: ['h8', 'credit-impulse'] as const,
  cloSpreadProxy: ['clo', 'spread-proxy'] as const,
  cloFilings: (limit: number) => ['clo', 'filings', limit] as const,
  kbraPresales: (assetClass: string | undefined) =>
    ['kbra', 'presales', assetClass ?? 'all'] as const,

  // Analyst briefings
  briefings: ['briefings'] as const,
  briefing: (id: string) => ['briefings', id] as const,
  latestBriefing: ['briefings', 'latest'] as const,

  // Freshness
  freshness: ['freshness'] as const,

  // Percentile context
  percentilesBatch: (ids: string[], windowDays: number) =>
    ['percentiles', windowDays, [...ids].sort().join(',')] as const,

  // Home: what changed / pins / watchlist hits
  movers: ['movers'] as const,
  pins: ['pins'] as const,
  watchlistHits: ['watchlists', 'hits'] as const,
  articleCounts: (params: Record<string, unknown>) => ['article-counts', params] as const,

  // Watchlists
  watchlists: ['watchlists'] as const,
  watchlistResults: (id: string) => ['watchlists', id, 'results'] as const,

  // Issuer / deal pivot
  issuers: ['issuers'] as const,
  issuerSummary: (q: string) => ['issuers', 'summary', q] as const,

  // ABS issuance (SIFMA)
  absIssuance: ['abs', 'issuance'] as const,
};
