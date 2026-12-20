import React, { useEffect, useMemo, useState } from 'react';
import {
  Trophy, BarChart, Cpu, Layers, Database,
  Info, ShieldCheck, AlertTriangle, Activity,
} from 'lucide-react';
import {
  ResponsiveContainer, BarChart as RechartsBarChart, Bar, XAxis, YAxis,
  CartesianGrid, Tooltip,
} from 'recharts';

interface ModelResult {
  name: string;
  accuracy: number;
  phishing_precision: number;
  phishing_recall: number;
  phishing_f1: number;
  phishing_roc_auc: number;
  phishing_average_precision?: number;
  confusion_matrix: number[][];
}
interface ModelMetrics {
  dataset: string;
  records_used: number;
  records_skipped: number;
  class_counts: { phishing_0: number; legitimate_1: number };
  feature_names: string[];
  split: { strategy: string; test_size: number; random_state: number };
  champion: string;
  models: ModelResult[];
  warning?: string;
  feature_importances?: { feature: string; importance: number }[];
}

const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';
const pct = (value: number) => `${(value * 100).toFixed(2)}%`;

export const ModelInsightsView: React.FC = () => {
  const [metrics, setMetrics] = useState<ModelMetrics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    fetch(`${API_BASE}/api/model-metrics`)
      .then(async (response) => {
        if (!response.ok) throw new Error(`Model metrics request failed (${response.status})`);
        return response.json();
      })
      .then((data: ModelMetrics) => { if (active) setMetrics(data); })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : 'Unable to load model metrics.');
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const champion = useMemo(
    () => metrics?.models.find((model) => model.name === metrics.champion) || metrics?.models[0],
    [metrics],
  );

  const confusion = useMemo(() => {
    if (!champion?.confusion_matrix || champion.confusion_matrix.length !== 2) return null;
    // Dataset labels are 0=phishing and 1=legitimate. Treat phishing as positive.
    const [[tp, fn], [fp, tn]] = champion.confusion_matrix;
    return { tp, fp, fn, tn, total: tp + fp + fn + tn };
  }, [champion]);

  const featureData = metrics?.feature_importances?.slice(0, 12) || [];

  if (loading) {
    return <div className="rounded-3xl border border-slate-800 bg-slate-900/70 p-8 text-sm text-slate-300">Loading evaluation results from the PhishSheild backend…</div>;
  }
  if (error || !metrics || !champion) {
    return (
      <div className="rounded-3xl border border-rose-900/70 bg-rose-950/20 p-6 text-sm text-rose-200">
        <div className="flex items-center gap-2 font-semibold"><AlertTriangle className="h-5 w-5" /> Model insights unavailable</div>
        <p className="mt-2 text-rose-200/80">{error || 'The backend did not return a trained model report.'}</p>
        <p className="mt-2 text-xs text-slate-400">Start the FastAPI backend and refresh this page. No benchmark values are substituted when the API is unavailable.</p>
      </div>
    );
  }

  return (
    <div className="space-y-10 animate-fadeIn">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-800">
        <div>
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-indigo-950/80 border border-indigo-800 text-indigo-300 text-xs font-semibold uppercase tracking-wider mb-2">
            <Database className="w-3.5 h-3.5" />
            <span>{metrics.dataset} · {metrics.records_used.toLocaleString()} records</span>
          </div>
          <h2 className="text-2xl sm:text-3xl font-extrabold text-white tracking-tight">Machine Learning Insights & Model Evaluation</h2>
          <p className="text-xs sm:text-sm text-slate-400 mt-1 max-w-3xl">Evaluation results loaded from the training report used by the deployed PhishSheild model. Global feature importance describes overall model behaviour; individual TreeSHAP contributions are shown on each new scan result.</p>
        </div>
        <div className="p-3 rounded-2xl bg-slate-900/90 border border-cyan-800/60 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-cyan-500 to-blue-600 flex items-center justify-center text-white"><Trophy className="w-5 h-5" /></div>
          <div>
            <span className="text-[10px] uppercase font-bold text-slate-400 block">Deployed model</span>
            <span className="text-xs font-bold text-slate-100">{metrics.champion}</span>
          </div>
        </div>
      </div>

      <div className="p-4 sm:p-5 rounded-2xl bg-slate-900/90 border border-slate-800 flex items-start gap-3.5">
        <Info className="w-5 h-5 text-cyan-400 shrink-0 mt-0.5" />
        <div className="space-y-1 text-xs">
          <strong className="text-slate-200 block text-sm">Training and feature-selection details</strong>
          <p className="text-slate-400 leading-relaxed">The current inference pipeline extracts {metrics.feature_names.length} URL-only features locally from the submitted URL. The evaluation used a {((metrics.split.test_size || 0) * 100).toFixed(0)}% held-out split with {metrics.split.strategy}. No DNS lookup or remote page scraping is required for feature extraction.</p>
        </div>
      </div>

      <section className="space-y-4">
        <h3 className="text-base sm:text-lg font-bold text-white flex items-center gap-2"><Cpu className="w-5 h-5 text-cyan-400" /> Deployed model performance</h3>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[
            ['Accuracy', champion.accuracy],
            ['Phishing precision', champion.phishing_precision],
            ['Phishing recall', champion.phishing_recall],
            ['Phishing F1-score', champion.phishing_f1],
          ].map(([label, value]) => (
            <div key={String(label)} className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800">
              <p className="text-[11px] text-slate-400">{label}</p>
              <p className="mt-1 text-xl sm:text-2xl font-extrabold text-cyan-300">{pct(Number(value))}</p>
            </div>
          ))}
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-950/70 p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
          <span className="text-slate-300"><Activity className="inline w-4 h-4 mr-2 text-emerald-400" />ROC-AUC: <strong className="text-emerald-300">{champion.phishing_roc_auc.toFixed(5)}</strong></span>
          <span className="text-slate-400">Held-out samples: <strong className="text-slate-200">{confusion?.total.toLocaleString() || '—'}</strong></span>
          <span className="text-slate-400">Features: <strong className="text-slate-200">{metrics.feature_names.length}</strong></span>
        </div>
      </section>

      <section className="space-y-4">
        <h3 className="text-base sm:text-lg font-bold text-white flex items-center gap-2"><BarChart className="w-5 h-5 text-cyan-400" /> Trained model comparison</h3>
        <div className="overflow-x-auto rounded-2xl border border-slate-800 bg-slate-950/70">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900 text-slate-400 uppercase text-[10px]"><tr>
              <th className="py-3 px-4">Model</th><th className="py-3 px-4">Accuracy</th><th className="py-3 px-4">Phishing F1</th><th className="py-3 px-4">Precision</th><th className="py-3 px-4">Recall</th><th className="py-3 px-4">ROC-AUC</th>
            </tr></thead>
            <tbody className="divide-y divide-slate-800/70">{metrics.models.map((model) => (
              <tr key={model.name} className={model.name === metrics.champion ? 'bg-cyan-950/30' : ''}>
                <td className="py-3 px-4 font-semibold text-slate-200">{model.name}{model.name === metrics.champion && <span className="ml-2 text-[9px] text-cyan-300">DEPLOYED</span>}</td>
                <td className="py-3 px-4 font-mono">{pct(model.accuracy)}</td><td className="py-3 px-4 font-mono text-cyan-300">{pct(model.phishing_f1)}</td><td className="py-3 px-4 font-mono">{pct(model.phishing_precision)}</td><td className="py-3 px-4 font-mono">{pct(model.phishing_recall)}</td><td className="py-3 px-4 font-mono text-emerald-300">{model.phishing_roc_auc.toFixed(5)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <p className="text-[11px] text-slate-500">Only models present in the saved training report are shown. Benchmark metrics are dataset-specific and are not a guarantee of real-world detection performance.</p>
      </section>

      {confusion && <section className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800 shadow-xl space-y-4">
        <div><h3 className="text-base font-bold text-white">Confusion matrix · {champion.name}</h3><p className="text-xs text-slate-400 mt-1">Held-out evaluation set. Phishing is treated as the positive class.</p></div>
        <div className="grid grid-cols-2 gap-3">
          {[
            ['True positive', confusion.tp, 'Correctly identified phishing', 'emerald'],
            ['False negative', confusion.fn, 'Phishing incorrectly marked legitimate', 'rose'],
            ['False positive', confusion.fp, 'Legitimate incorrectly marked phishing', 'amber'],
            ['True negative', confusion.tn, 'Correctly identified legitimate', 'cyan'],
          ].map(([label, value, detail, color]) => {
            const palette: Record<string, string> = {
              emerald: 'bg-emerald-950/30 border-emerald-800/60 text-emerald-300 text-emerald-200',
              rose: 'bg-rose-950/30 border-rose-800/60 text-rose-300 text-rose-200',
              amber: 'bg-amber-950/30 border-amber-800/60 text-amber-300 text-amber-200',
              cyan: 'bg-cyan-950/30 border-cyan-800/60 text-cyan-300 text-cyan-200',
            };
            const [background, border, labelColor, valueColor] = palette[String(color)].split(' ');
            return <div key={String(label)} className={`p-4 rounded-2xl ${background} border ${border} text-center`}>
              <span className={`text-[10px] font-bold uppercase ${labelColor}`}>{label}</span><p className={`text-2xl font-extrabold ${valueColor} mt-1`}>{Number(value).toLocaleString()}</p><span className="text-[10px] text-slate-400">{detail}</span>
            </div>;
          })}
        </div>
      </section>}

      <section className="p-6 sm:p-8 rounded-3xl bg-slate-900/80 border border-slate-800 shadow-xl space-y-5">
        <div><h3 className="text-base sm:text-lg font-bold text-white flex items-center gap-2"><Layers className="w-5 h-5 text-cyan-400" /> Global feature importance · {champion.name}</h3><p className="text-xs text-slate-400 mt-1">Feature importances read from the deployed tree model. These are global model-level importances, not per-URL SHAP explanations.</p></div>
        {featureData.length ? <div className="h-80 w-full"><ResponsiveContainer width="100%" height="100%"><RechartsBarChart data={featureData} layout="vertical" margin={{ top: 4, right: 18, left: 18, bottom: 4 }}><CartesianGrid strokeDasharray="3 3" stroke="#1e293b" horizontal={false} /><XAxis type="number" stroke="#64748b" tickFormatter={(v) => `${(Number(v) * 100).toFixed(0)}%`} /><YAxis type="category" dataKey="feature" width={145} stroke="#94a3b8" fontSize={10} /><Tooltip contentStyle={{ backgroundColor: '#020617', borderColor: '#334155', borderRadius: '0.75rem', fontSize: '11px' }} formatter={(v: number) => [`${(v * 100).toFixed(2)}%`, 'Importance']} /><Bar dataKey="importance" fill="#06b6d4" radius={[0, 5, 5, 0]} /></RechartsBarChart></ResponsiveContainer></div> : <div className="rounded-xl border border-slate-800 p-4 text-xs text-slate-400">Feature importance values are not available in the current API response.</div>}
      </section>

      <div className="rounded-2xl border border-amber-900/50 bg-amber-950/20 p-4 text-xs text-amber-100/80 flex gap-3"><ShieldCheck className="w-5 h-5 shrink-0 text-amber-300" /><p><strong className="text-amber-200">Evaluation note:</strong> {metrics.warning || 'Metrics are based on the held-out dataset split.'} The current training report does not include saved ROC curve coordinates or per-instance SHAP values, so this page does not fabricate those visualisations.</p></div>
    </div>
  );
};
