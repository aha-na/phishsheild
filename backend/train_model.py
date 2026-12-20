"""Train PhishSheild's URL-only classifier.

PhiUSIIL labels: 0 = phishing, 1 = legitimate.
The split groups canonicalised hostnames to reduce hostname leakage.
"""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
import joblib
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score, average_precision_score, classification_report, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit
try:
    from ml_model import FEATURE_NAMES, canonicalize_url, feature_row
except ImportError:
    from backend.ml_model import FEATURE_NAMES, canonicalize_url, feature_row

ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--test-size", type=float, default=0.20)
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--trees", type=int, default=200)
    args = parser.parse_args()
    df = pd.read_csv(args.data, usecols=["URL", "label"]).dropna(subset=["URL", "label"]).drop_duplicates(subset=["URL"]).copy()
    df["label"] = pd.to_numeric(df["label"], errors="coerce")
    df = df.dropna(subset=["label"])
    df["label"] = df["label"].astype(int)
    if not set(df["label"].unique()).issubset({0, 1}) or df["label"].nunique() != 2:
        raise ValueError("Expected both binary labels: 0=phishing, 1=legitimate")
    rows, labels, groups = [], [], []
    skipped = 0
    for url, label in zip(df.URL, df.label):
        try:
            rows.append(feature_row(url))
            _, host = canonicalize_url(url)
            labels.append(int(label))
            groups.append(host)
        except (ValueError, TypeError):
            skipped += 1
    X = pd.DataFrame(rows, columns=FEATURE_NAMES)
    y = pd.Series(labels, name="label")
    splitter = GroupShuffleSplit(n_splits=1, test_size=args.test_size, random_state=args.random_state)
    train_idx, test_idx = next(splitter.split(X, y, groups=groups))
    X_train, X_test, y_train, y_test = X.iloc[train_idx], X.iloc[test_idx], y.iloc[train_idx], y.iloc[test_idx]
    candidates = {
        "Random Forest": RandomForestClassifier(n_estimators=args.trees, min_samples_leaf=2, max_features="sqrt", class_weight="balanced_subsample", n_jobs=-1, random_state=args.random_state),
        "Extra Trees": ExtraTreesClassifier(n_estimators=args.trees, min_samples_leaf=2, max_features="sqrt", class_weight="balanced", n_jobs=-1, random_state=args.random_state),
    }
    results, fitted = [], {}
    for name, model in candidates.items():
        print(f"Training {name} ...", flush=True)
        model.fit(X_train, y_train)
        pred = model.predict(X_test)
        score = model.predict_proba(X_test)[:, list(model.classes_).index(0)]
        result = {
            "name": name,
            "accuracy": float(accuracy_score(y_test, pred)),
            "phishing_precision": float(precision_score(y_test, pred, pos_label=0, zero_division=0)),
            "phishing_recall": float(recall_score(y_test, pred, pos_label=0, zero_division=0)),
            "phishing_f1": float(f1_score(y_test, pred, pos_label=0, zero_division=0)),
            "phishing_roc_auc": float(roc_auc_score((y_test == 0).astype(int), score)),
            "phishing_average_precision": float(average_precision_score((y_test == 0).astype(int), score)),
            "confusion_matrix_labels": ["phishing (0)", "legitimate (1)"],
            "confusion_matrix": confusion_matrix(y_test, pred, labels=[0, 1]).tolist(),
            "classification_report": classification_report(y_test, pred, labels=[0,1], target_names=["phishing","legitimate"], output_dict=True, zero_division=0),
        }
        results.append(result); fitted[name] = model
        print(f"{name}: accuracy={result['accuracy']:.4f}, phishing F1={result['phishing_f1']:.4f}, recall={result['phishing_recall']:.4f}", flush=True)
    winner = max(results, key=lambda r: (r["phishing_f1"], r["phishing_recall"]))
    artifact = {"model": fitted[winner["name"]], "feature_names": FEATURE_NAMES, "label_mapping": {"0":"phishing","1":"legitimate"}, "champion": winner["name"], "trained_at_utc": datetime.now(timezone.utc).isoformat(), "dataset": Path(args.data).name, "canonicalization": "leading www. removed before feature extraction"}
    MODEL_DIR.mkdir(exist_ok=True)
    joblib.dump(artifact, MODEL_DIR / "phishsheild_model.joblib", compress=3)
    report = {"dataset": Path(args.data).name, "records_used": len(y), "records_skipped": skipped, "class_counts":{"phishing_0":int((y==0).sum()),"legitimate_1":int((y==1).sum())}, "feature_names":FEATURE_NAMES, "split":{"strategy":"GroupShuffleSplit by canonical hostname (leading www removed)","test_size":args.test_size,"random_state":args.random_state}, "champion":winner["name"], "models":results, "warning":"Held-out metrics are dataset-specific. Independent external validation is required before production use."}
    (MODEL_DIR/"training_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Saved model and metrics.")
if __name__ == "__main__": main()
