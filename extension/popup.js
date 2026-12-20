const API_BASE = 'http://127.0.0.1:8000';
const siteUrl = document.getElementById('site-url');
const scanButton = document.getElementById('scan-button');
const message = document.getElementById('message');
const resultBox = document.getElementById('result');
let activeUrl = '';

function showError(text) {
  resultBox.classList.add('hidden');
  message.textContent = text;
}

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.url) throw new Error('Could not read the active tab URL.');
  activeUrl = tab.url;
  siteUrl.textContent = activeUrl;
  const supported = /^https?:\/\//i.test(activeUrl);
  scanButton.disabled = !supported;
  if (!supported) message.textContent = 'This page type cannot be scanned. Open a normal http:// or https:// website.';
}

function displayResult(data) {
  const trusted = data.trusted_domain_match === true;
  const impersonation = data.brand_impersonation_match === true;
  const phishing = !trusted && (impersonation || data.label === 'phishing' || data.is_phishing === true);
  const score = Math.round(Number(data.phishing_probability) * 100);
  document.getElementById('verdict').textContent = trusted ? `Recognised domain: ${data.trusted_domain?.service || data.trusted_domain?.domain || 'listed service'}` : impersonation ? `Possible ${data.impersonated_domain?.service || data.impersonated_domain?.domain || 'brand'} impersonation` : phishing ? 'Potential phishing' : 'Likely legitimate';
  document.getElementById('score').textContent = `${score}%`;
  document.getElementById('meter-fill').style.width = `${Math.max(0, Math.min(100, score))}%`;
  document.getElementById('meter-fill').style.background = phishing ? '#ff667d' : '#45d6a0';
  document.getElementById('result-icon').textContent = phishing ? '!' : '✓';
  document.getElementById('result-icon').style.color = phishing ? '#ff8798' : '#45d6a0';
  document.getElementById('model-name').textContent = `Model: ${data.model || 'PhishSheild Random Forest'} · Saved to scan history`;
  resultBox.classList.remove('hidden');
  message.textContent = trusted ? `Recognised-domain rule applied. Raw model score: ${Math.round(Number(data.model_phishing_probability) * 100)}%. This is not a safety guarantee; user-generated content can still be harmful.` : impersonation ? `Hostname impersonation heuristic matched ${data.impersonated_domain?.domain}. Raw Random Forest score: ${Math.round(Number(data.model_phishing_probability) * 100)}%.` : 'Scan completed.';
}

scanButton.addEventListener('click', async () => {
  if (!activeUrl) return;
  scanButton.disabled = true;
  resultBox.classList.add('hidden');
  message.textContent = 'Scanning URL with the PhishSheild model…';
  try {
    const response = await fetch(`${API_BASE}/api/scan`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: activeUrl })
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `API request failed (${response.status}).`);
    displayResult(data);
  } catch (error) {
    showError(`${error.message} Make sure the PhishSheild backend is running at ${API_BASE}.`);
  } finally {
    scanButton.disabled = false;
  }
});

getActiveTab().catch(error => showError(error.message));
