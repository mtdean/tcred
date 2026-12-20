import { lazy, Suspense, useCallback, useState } from 'react';
import { Route, Routes } from 'react-router-dom';
import TopBar from './components/layout/TopBar';
import StatusBar from './components/layout/StatusBar';
import PullToRefresh from './components/layout/PullToRefresh';
import CommandPalette from './components/layout/CommandPalette';
import { useCommandPaletteHotkey } from './lib/useCommandPaletteHotkey';
import ToastHost from './components/shared/ToastHost';
import LoadingCursor from './components/shared/LoadingCursor';
import HomePage from './pages/HomePage';

// Home ships in the main bundle (it's the landing page); every other tab is
// its own chunk, fetched the first time it's opened. Forecasts/Stress Lab and
// Private Credit are the heavy ones — this keeps them off the phone's
// first load.
const NewsPage = lazy(() => import('./pages/NewsPage'));
const MarketsPage = lazy(() => import('./pages/MarketsPage'));
const MacroPage = lazy(() => import('./pages/MacroPage'));
const ForecastsPage = lazy(() => import('./pages/ForecastsPage'));
const GlobalPage = lazy(() => import('./pages/GlobalPage'));
const PrivateCreditPage = lazy(() => import('./pages/PrivateCreditPage'));
const RegulatoryPage = lazy(() => import('./pages/RegulatoryPage'));
const AnalystPage = lazy(() => import('./pages/AnalystPage'));
const WatchlistsPage = lazy(() => import('./pages/WatchlistsPage'));
const EntityLookupPage = lazy(() => import('./pages/EntityLookupPage'));

export default function App() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const openPalette = useCallback(() => setPaletteOpen(true), []);
  useCommandPaletteHotkey(openPalette);

  return (
    <div className="app-shell">
      <TopBar onOpenPalette={openPalette} />
      <PullToRefresh>
        <Suspense fallback={<LoadingCursor />}>
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/news" element={<NewsPage />} />
            <Route path="/markets" element={<MarketsPage />} />
            <Route path="/macro" element={<MacroPage />} />
            <Route path="/forecasts" element={<ForecastsPage />} />
            <Route path="/global" element={<GlobalPage />} />
            <Route path="/private-credit" element={<PrivateCreditPage />} />
            <Route path="/regulatory" element={<RegulatoryPage />} />
            <Route path="/analyst" element={<AnalystPage />} />
            <Route path="/watchlists" element={<WatchlistsPage />} />
            <Route path="/lookup" element={<EntityLookupPage />} />
          </Routes>
        </Suspense>
      </PullToRefresh>
      <StatusBar />
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
      <ToastHost />
    </div>
  );
}
