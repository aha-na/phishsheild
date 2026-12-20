# PhishSheild URL-only model

The feature extractor and inference pipeline use only the submitted URL string. They do not fetch webpages.

## Important improvements
- A leading `www.` is canonicalised away, so `example.com` and `www.example.com` have identical feature vectors and predictions.
- Brand names such as Microsoft, PayPal, Amazon and Netflix are not suspicious tokens by themselves.
- Training groups canonicalised hostnames so `example.com` and `www.example.com` cannot leak across train/test partitions.
- Global feature importance is explicitly labelled as global, not a per-URL causal explanation.

## Setup (Windows PowerShell, from repository root)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
```

## Train
```powershell
python backend/train_model.py --data path/to/PhiUSIIL_Phishing_URL_Dataset.csv
```

## Test
```powershell
python backend/predict.py https://google.com
python backend/predict.py https://www.google.com
python backend/predict.py https://microsoft.com
python backend/predict.py https://www.microsoft.com
```

The root and `www` forms should produce identical feature values and predictions. Dataset metrics are not a guarantee of real-world performance; evaluate against a separately sourced, current external test set before production deployment.
