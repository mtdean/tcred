import BDCMonitorPanel from '../components/private_credit/BDCMonitorPanel';
import CommercialRealEstatePanel from '../components/private_credit/CommercialRealEstatePanel';
import CoverageBySizePanel from '../components/private_credit/CoverageBySizePanel';
import FloatingRatePanel from '../components/private_credit/FloatingRatePanel';
import SectorPerformancePanel from '../components/private_credit/SectorPerformancePanel';

export default function PrivateCreditPage() {
  return (
    <div className="stack">
      <FloatingRatePanel />
      <CoverageBySizePanel />
      <CommercialRealEstatePanel />
      <SectorPerformancePanel />
      <BDCMonitorPanel />
    </div>
  );
}
