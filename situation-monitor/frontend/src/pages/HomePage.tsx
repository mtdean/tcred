import DigestPanel from '../components/home/DigestPanel';
import { lazy, Suspense } from 'react';
import Panel from '../components/shared/Panel';
import LoadingCursor from '../components/shared/LoadingCursor';
import TopArticlesPanel from '../components/home/TopArticlesPanel';
import RecentFilingsStrip from '../components/home/RecentFilingsStrip';
import WhatChangedPanel, { PinnedPanel } from '../components/home/WhatChangedPanel';
import WatchlistHitsPanel from '../components/home/WatchlistHitsPanel';

// The three chart panels are the only things on Home that need the charting
// library (~400 kB). Loading them lazily keeps it out of the first download,
// so the digest, the what-changed strip and the story lists paint first.
const HYOASPanel = lazy(() => import('../components/home/HYOASPanel'));
const ForwardCurvePanel = lazy(() => import('../components/home/ForwardCurvePanel'));
const SofrPanel = lazy(() => import('../components/home/SofrPanel'));

function ChartFallback({ title }: { title: string }) {
  return (
    <Panel title={title}>
      <LoadingCursor />
    </Panel>
  );
}

export default function HomePage() {
  return (
    <div className="stack">
      {/* The morning read, top to bottom: your pins, what moved overnight,
          the digest, what hit your watchlists, then the story lists. */}
      <PinnedPanel />
      <WhatChangedPanel />

      <div className="grid-2">
        <DigestPanel />
        {/* Stacked rates column matches the digest's height — three equal
            grid rows so HY OAS no longer leaves dead space below it. */}
        <div
          style={{
            display: 'grid',
            gridTemplateRows: '1fr 1fr 1fr',
            gap: 12,
            minHeight: 0,
          }}
        >
          <Suspense fallback={<ChartFallback title="HY OAS" />}>
            <HYOASPanel />
          </Suspense>
          <Suspense fallback={<ChartFallback title="Forward Curve" />}>
            <ForwardCurvePanel />
          </Suspense>
          <Suspense fallback={<ChartFallback title="SOFR" />}>
            <SofrPanel />
          </Suspense>
        </div>
      </div>

      <WatchlistHitsPanel />

      <div className="grid-2">
        <TopArticlesPanel title="Top Stories — Credit" category="credit" />
        <TopArticlesPanel title="Top Stories — Macro" category="macro" />
      </div>

      <div className="grid-2">
        <TopArticlesPanel
          title="Research & Analyst Notes"
          sourceType="research"
          minScore={3}
          limit={6}
        />
        <TopArticlesPanel
          title="Distressed & Restructuring"
          sourceType="restructuring"
          minScore={3}
          limit={6}
        />
      </div>

      <RecentFilingsStrip />
    </div>
  );
}
