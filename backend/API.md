# PhishSheild API

## Start the backend

From the project root:

```powershell
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

API docs: http://127.0.0.1:8000/docs

## Test the API

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/health
$body = @{ url = "https://www.google.com" } | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/scan -Method Post -ContentType "application/json" -Body $body
```

The `/api/scan` endpoint returns the actual trained model prediction and stores the scan in SQLite. `/api/scans` lists recent records and `/api/feedback` stores user feedback.

## Start the frontend

In a second terminal, from the project root:

```powershell
npm install
npm run dev  # Vite serves on http://localhost:3000 by default
```

Set `VITE_API_BASE_URL` in a root `.env` file if the API is hosted somewhere other than `http://127.0.0.1:8000`. Restart Vite after changing `.env`.

The frontend maps the model's phishing score to UI bands: 70% or higher = High Risk, 30–69% = Suspicious, below 30% = Safe. These are application display thresholds, not independently calibrated probabilities. The UI explicitly warns that a low score does not guarantee safety.


## SQLite-backed history and feedback

All scan history and user feedback are stored in `backend/phishshield.db`. The React app reads and writes these records through the API; browser localStorage is not the source of truth.

- `GET /api/scans?limit=50` — returns recent scans, extracted model features, and the latest feedback value (if any).
- `DELETE /api/scans/{scan_id}` — deletes one scan and its feedback records.
- `DELETE /api/scans` — clears all scan and feedback records.
- `POST /api/feedback` — records `correct`, `false_positive`, or `false_negative` feedback for an existing scan.

Feedback is collected for later review; submitting feedback does not automatically retrain the model.

## Trusted platform domain handling

The API applies a transparent hostname reputation rule for `youtube.com` and
`youtu.be` (including genuine subdomains). Matching uses DNS-label boundaries,
so lookalikes such as `youtube.com.evil.example` are not trusted. For a match,
`phishing_probability` is the final display score (0.0), while
`model_phishing_probability` preserves the raw Random Forest score and SHAP
continues to explain that raw model output. `trusted_domain_match` and
`assessment_note` identify the rule. This is a narrow heuristic, not a guarantee
that every page or user-generated link on the platform is safe.


## Curated domain-reputation layer

The backend reads `backend/trusted_domains.json` for a small, explicitly curated list of recognised platform domains. Matching is performed on the exact hostname or a true subdomain boundary (for example, `www.nodejs.org` matches `nodejs.org`, while `nodejs.org.attacker.example` does not). Add or remove entries in that JSON file; each entry has `domain`, `service`, and `category`.

A match is a reputation signal, not a certificate that every page, account, download, or user-generated item hosted there is safe. The API retains the raw Random Forest score and TreeSHAP explanation separately from the domain-list assessment. The list is local and curated; it is not a live reputation feed.


### Brand impersonation hostname heuristic
The API checks whether a complete curated brand domain (for example `nodejs.org`) appears inside a hostname but is followed by a different domain (`nodejs.org.attacker.example`). Such URLs receive a separate impersonation warning and a minimum 90% final risk score. The raw Random Forest score and SHAP explanation remain unchanged. This heuristic is a signal, not a proof of maliciousness.
