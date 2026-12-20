import React, { useState, useEffect } from 'react';
import { Header, ActiveTab } from './components/Header';
import { Footer } from './components/Footer';
import { ScannerView } from './components/ScannerView';
import { ScanResultView } from './components/ScanResultView';
import { HistoryView } from './components/HistoryView';
import { AnalyticsView } from './components/AnalyticsView';
import { ModelInsightsView } from './components/ModelInsightsView';
import { LearnProtectView } from './components/LearnProtectView';
import { ExtensionSimulatorView } from './components/ExtensionSimulatorView';
import { QrScannerModal } from './components/QrScannerModal';
import { ScanResult } from './types';
import { analyzeUrl } from './utils/mlEngine';

export default function App() {
  const [activeTab, setActiveTab] = useState<ActiveTab>('scanner');
  const [scans, setScans] = useState<ScanResult[]>([]);
  const [currentScan, setCurrentScan] = useState<ScanResult | null>(null);
  const [isScanning, setIsScanning] = useState(false);
  const [scanStage, setScanStage] = useState('');
  const [isQrModalOpen, setIsQrModalOpen] = useState(false);
  const [scanError, setScanError] = useState('');

  const apiBase = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

  const mapApiScan = (row: any): ScanResult => {
    const mapped = analyzeUrl(row.url);
    const probability = Number(row.phishing_probability ?? 0);
    const trustedDomainMatch = Boolean(row.trusted_domain_match);
    const brandImpersonationMatch = Boolean(row.brand_impersonation_match);
    const impersonatedDomain = row.impersonated_domain?.domain || undefined;
    const trustedDomainName = row.trusted_domain?.service || row.trusted_domain?.domain || undefined;
    const modelProbability = Number(row.model_phishing_probability ?? probability);
    const riskScore = trustedDomainMatch ? 0 : brandImpersonationMatch ? Math.max(90, Math.round(probability * 100)) : Math.round(probability * 100);
    return {
      ...mapped,
      id: String(row.id),
      timestamp: row.created_at ? new Date(`${row.created_at.replace(' ', 'T')}Z`).getTime() : Date.now(),
      predictedClass: probability >= 0.70 ? 'High Risk' : probability >= 0.30 ? 'Suspicious' : 'Safe',
      riskScore,
      confidence: Math.round(Math.max(modelProbability, 1 - modelProbability) * 100),
      trustedDomainMatch,
      trustedDomainName,
      brandImpersonationMatch,
      impersonatedDomain,
      modelPhishingScore: Math.round(modelProbability * 100),
      userFeedback: row.user_feedback || null,
      shapFactors: (row.shap_explanation?.factors || []).slice(0, 8).map((factor: any) => ({
        featureName: factor.feature,
        displayName: factor.feature.replaceAll('_', ' ').replace(/\b\w/g, (letter: string) => letter.toUpperCase()),
        impact: Number(factor.impact_percentage_points),
        description: `Feature value: ${factor.value}. ${Number(factor.impact_percentage_points) >= 0 ? 'Raises' : 'Lowers'} the model's phishing score.`,
        isPositive: Number(factor.impact_percentage_points) > 0,
      })),
      plainLanguageAdvice: trustedDomainMatch
        ? `This URL matches the configured recognised-domain list${trustedDomainName ? ` (${trustedDomainName})` : ""}. The final platform-domain assessment is low risk; the underlying ML model scored it ${Math.round(modelProbability * 100)}% phishing. This domain match is not a guarantee that every page or user-generated link is safe.`
        : brandImpersonationMatch
          ? `Warning: this hostname contains the complete ${impersonatedDomain || 'recognised brand'} domain but is hosted under a different registered domain. This resembles a brand-impersonation URL. The raw Random Forest score was ${Math.round(modelProbability * 100)}%; a separate hostname heuristic raised the final risk assessment to ${riskScore}%.`
          : `The trained model classified this URL as ${row.label} with a ${riskScore}% phishing score. This is a model estimate, not a guarantee of safety.`,
    };
  };

  const refreshHistory = async () => {
    const response = await fetch(`${apiBase}/api/scans?limit=200`);
    if (!response.ok) throw new Error('Unable to load scan history from the database.');
    const rows = await response.json();
    const loaded = rows.map(mapApiScan);
    setScans(loaded);
    setCurrentScan((current) => current ? loaded.find((item) => item.id === current.id) || current : loaded[0] || null);
    return loaded;
  };

  useEffect(() => {
    refreshHistory().catch((error) => setScanError(error.message));
  }, []);

  const executeScan = async (rawUrl: string) => {
    setIsScanning(true);
    setScanError('');
    setScanStage('Sending URL to the PhishSheild ML backend...');

    try {
      const response = await fetch(`${apiBase}/api/scan`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: rawUrl }),
      });

      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.detail || `Backend returned HTTP ${response.status}`);
      }

      // Use the backend final assessment. For configured trusted domains, the
      // raw model score remains separately available for transparent reporting.
      const result = analyzeUrl(rawUrl);
      const phishingProbability = Number(payload.phishing_probability);
      const modelProbability = Number(payload.model_phishing_probability ?? phishingProbability);
      const trustedDomainMatch = Boolean(payload.trusted_domain_match);
      const brandImpersonationMatch = Boolean(payload.brand_impersonation_match);
      const impersonatedDomain = payload.impersonated_domain?.domain || undefined;
      const trustedDomainName = payload.trusted_domain?.service || payload.trusted_domain?.domain || undefined;
      const riskScore = trustedDomainMatch ? 0 : brandImpersonationMatch ? Math.max(90, Math.round(phishingProbability * 100)) : Math.round(phishingProbability * 100);
      const predictedClass =
        phishingProbability >= 0.70 ? 'High Risk' :
        phishingProbability >= 0.30 ? 'Suspicious' : 'Safe';

      result.id = payload.scan_id || result.id;
      result.predictedClass = predictedClass;
      result.riskScore = riskScore;
      result.confidence = Math.round(Math.max(modelProbability, 1 - modelProbability) * 100);
      result.trustedDomainMatch = trustedDomainMatch;
      result.trustedDomainName = trustedDomainName;
      result.brandImpersonationMatch = brandImpersonationMatch;
      result.impersonatedDomain = impersonatedDomain;
      result.modelPhishingScore = Math.round(modelProbability * 100);
      result.shapFactors = (payload.shap_explanation?.factors || []).slice(0, 8).map((factor: any) => ({
        featureName: factor.feature,
        displayName: factor.feature.replaceAll('_', ' ').replace(/\b\w/g, (letter: string) => letter.toUpperCase()),
        impact: Number(factor.impact_percentage_points),
        description: `Feature value: ${factor.value}. ${Number(factor.impact_percentage_points) >= 0 ? 'Raises' : 'Lowers'} the model's phishing score.`,
        isPositive: Number(factor.impact_percentage_points) > 0,
      }));
      result.plainLanguageAdvice = trustedDomainMatch
        ? `This URL matches the configured recognised-domain list${trustedDomainName ? ` (${trustedDomainName})` : ""}. The final platform-domain assessment is low risk; the underlying ML model scored it ${Math.round(modelProbability * 100)}% phishing. This domain match is not a guarantee that every page or user-generated link is safe.`
        : predictedClass === 'High Risk'
          ? `The trained ${payload.model} model flagged this URL with a ${riskScore}% phishing score. Do not enter passwords, one-time codes, or payment details. Verify the destination through the organisation's official website.`
          : predictedClass === 'Suspicious'
          ? `The trained ${payload.model} model returned an uncertain result (${riskScore}% phishing score). Treat this link cautiously and verify the exact domain before interacting.`
          : `The trained ${payload.model} model returned a low phishing score (${riskScore}%). This is not a guarantee that the website is safe; verify the domain before sharing sensitive information.`;
      result.actionableSteps =
        brandImpersonationMatch
          ? ['Do not open links or enter credentials on this hostname.', 'Navigate to the organisation using its known official domain.', 'Report the URL as a possible brand-impersonation attempt.']
          : predictedClass === 'High Risk'
          ? ['Do not enter credentials or payment details.', 'Open the organisation website using a trusted bookmark or typed address.', 'Report the link if it arrived unexpectedly.']
          : ['Check the exact hostname carefully.', 'Avoid entering sensitive information unless you have independently verified the site.', 'Remember that HTTPS alone does not prove a website is legitimate.'];
      setScans((previous) => [result, ...previous.filter((item) => item.id !== result.id)]);
      setCurrentScan(result);
      setActiveTab('result');
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to reach the ML backend.';
      setScanError(`${message}. Make sure the FastAPI server is running.`);
    } finally {
      setIsScanning(false);
      setScanStage('');
    }
  };

  const handleFeedback = async (
    scanId: string,
    type: 'correct' | 'false_positive' | 'false_negative'
  ) => {
    const response = await fetch(`${apiBase}/api/feedback`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scan_id: scanId, feedback: type }),
    });
    if (!response.ok) throw new Error('Feedback could not be saved to the database.');
    setScans((previous) => previous.map((item) => item.id === scanId ? { ...item, userFeedback: type } : item));
    setCurrentScan((current) => current?.id === scanId ? { ...current, userFeedback: type } : current);
  };

  const handleDeleteScan = async (id: string) => {
    const response = await fetch(`${apiBase}/api/scans/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (!response.ok) throw new Error('Could not delete scan from the database.');
    const updated = scans.filter((item) => item.id !== id);
    setScans(updated);
    if (currentScan?.id === id) setCurrentScan(updated[0] || null);
  };

  const handleClearHistory = async () => {
    const response = await fetch(`${apiBase}/api/scans`, { method: 'DELETE' });
    if (!response.ok) throw new Error('Could not clear database scan history.');
    setScans([]);
    setCurrentScan(null);
  };

  const handleSelectPastScan = (scan: ScanResult) => {
    setCurrentScan(scan);
    setActiveTab('result');
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans selection:bg-cyan-500/30 selection:text-cyan-200">
      {/* Top Navigation */}
      <Header
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        hasActiveResult={Boolean(currentScan)}
        historyCount={scans.length}
      />

      {/* Main Content View Container */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 pt-8">
        {activeTab === 'scanner' && (
          <ScannerView
            onScan={executeScan}
            isScanning={isScanning}
            scanStage={scanStage}
            scanError={scanError}
            recentScan={currentScan}
            onViewResult={() => setActiveTab('result')}
            onOpenQrModal={() => setIsQrModalOpen(true)}
          />
        )}

        {activeTab === 'result' && currentScan && (
          <ScanResultView
            scan={currentScan}
            onBackToScanner={() => setActiveTab('scanner')}
            onFeedback={handleFeedback}
          />
        )}

        {activeTab === 'history' && (
          <HistoryView
            scans={scans}
            onSelectScan={handleSelectPastScan}
            onDeleteScan={handleDeleteScan}
            onClearHistory={handleClearHistory}
            onNavigateToScanner={() => setActiveTab('scanner')}
          />
        )}

        {activeTab === 'analytics' && <AnalyticsView scans={scans} />}

        {activeTab === 'model-insights' && <ModelInsightsView />}

        {activeTab === 'learn' && <LearnProtectView />}

        {activeTab === 'extension' && <ExtensionSimulatorView />}
      </main>

      {/* Footer */}
      <Footer onNavigate={setActiveTab} />

      {/* QR Code / Quishing Scanner Modal */}
      <QrScannerModal
        isOpen={isQrModalOpen}
        onClose={() => setIsQrModalOpen(false)}
        onDecodedUrl={(url) => executeScan(url)}
      />
    </div>
  );
}
