// Global: cross-country credit-cycle view — macro build-up and pressure for
// the US, Canada, Europe and Asia-Pacific side by side, as percentiles of each
// country's own history. One payload: GET /api/global/overview.

import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getGlobalOverview } from '../lib/api';
import Panel from '../components/shared/Panel';
import LoadingCursor from '../components/shared/LoadingCursor';
import EmptyState from '../components/shared/EmptyState';
import RangeToggle from '../components/shared/RangeToggle';
import {
  CountryDetail,
  CycleClock,
  GlobalHeatmap,
  RegionalSpreads,
  SecuritisationPanel,
} from '../components/global/GlobalPanels';
import CreditCycleWatchPanel from '../components/global/CreditCycleWatchPanel';

const REGION_OPTIONS = ['ALL', 'AMERICAS', 'EUROPE', 'ASIA-PAC', 'LATAM'] as const;
type RegionOption = (typeof REGION_OPTIONS)[number];
const REGION_NAME: Record<RegionOption, string | null> = {
  ALL: null,
  AMERICAS: 'Americas',
  EUROPE: 'Europe',
  'ASIA-PAC': 'Asia-Pacific',
  LATAM: 'Latin America',
};

export default function GlobalPage() {
  const [params, setParams] = useSearchParams();
  const region = (REGION_OPTIONS as readonly string[]).includes(params.get('region') ?? '')
    ? (params.get('region') as RegionOption)
    : 'ALL';
  const q = useQuery({
    queryKey: ['global', 'overview'],
    queryFn: () => getGlobalOverview().then((r) => r.data),
    staleTime: 60 * 60_000,
  });

  const update = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value == null) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };

  if (q.isLoading) return <LoadingCursor />;
  const data = q.data;
  if (q.isError || !data || data.countries.every((c) => Object.keys(c.cells).length === 0)) {
    return (
      <Panel title="Global Credit Cycle">
        <EmptyState message="NO GLOBAL DATA YET — RUN THE global_macro JOB" />
      </Panel>
    );
  }

  const regionName = REGION_NAME[region];
  const countries = data.countries.filter(
    (c) => Object.keys(c.cells).length > 0 && (!regionName || c.region === regionName),
  );
  const selectedCode = params.get('country') ?? countries[0]?.code ?? 'US';
  const selected =
    data.countries.find((c) => c.code === selectedCode) ?? countries[0] ?? data.countries[0];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <RangeToggle options={REGION_OPTIONS} value={region} onChange={(v) => update('region', v === 'ALL' ? null : v)} />
        <span className="mono dim" style={{ fontSize: 10 }}>
          {countries.length} ECONOMIES · LATEST PRINT {data.as_of ?? "—"} · SOURCES: BIS, OECD/FRED, ICE BOFA, ECB, EUROSTAT, AFME, UK INSOLVENCY SERVICE, BOC, OSB, BOJ, HKMA, BCB
        </span>
      </div>
      <GlobalHeatmap
        data={data}
        countries={countries}
        selected={selected.code}
        onSelect={(code) => update('country', code)}
        title="Global Credit-Cycle Heatmap"
        showPhase
        groups={[
          { key: 'buildup', title: 'BUILD-UP · CREDIT, HOUSING, DEBT SERVICE', composite: 'BUILD-UP' },
          { key: 'pressure', title: 'PRESSURE · POLICY, CURVE, INFLATION, JOBS', composite: 'PRESSURE' },
        ]}
        footnote="Italic grey = stale source (not counted in composites). Hot build-up means vulnerability is accumulating; the pressure columns are where stress shows. Curve is reverse-oriented (inversion = hot). BIS quarterly data lags ~2 quarters. Click a row for its history."
      />
      <CreditCycleWatchPanel />
      <div className="grid-2">
        <CycleClock countries={countries} selected={selected.code} onSelect={(code) => update('country', code)} />
        <RegionalSpreads data={data} />
      </div>
      <GlobalHeatmap
        data={data}
        countries={countries}
        selected={selected.code}
        onSelect={(code) => update('country', code)}
        title="Lending Conditions & Credit Quality"
        groups={[
          { key: 'conditions', title: 'LENDING CONDITIONS · BANK SURVEYS, FINANCIAL STRESS', composite: 'TIGHTENING' },
          { key: 'quality', title: 'CREDIT QUALITY · BAD LOANS, INSOLVENCIES', composite: 'DISTRESS' },
        ]}
        minCells={2}
        footnote="Coverage varies by country — each cell is that country's own series, so compare heat, not levels (US NPL cells are bank delinquency rates; euro-area NPL ratios cover significant institutions). Lending standards are net % of banks tightening; insolvencies are y/y changes."
      />
      <SecuritisationPanel data={data} />
      <CountryDetail data={data} country={selected} />
    </div>
  );
}
