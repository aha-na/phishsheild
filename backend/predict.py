"""Load the trained model and score one URL."""
from pathlib import Path
import joblib
import pandas as pd
import shap
try:
    from ml_model import FEATURE_NAMES, canonicalize_url, extract_url_features, get_trusted_domain_match, get_brand_impersonation_match
except ImportError:
    from backend.ml_model import FEATURE_NAMES, canonicalize_url, extract_url_features, get_trusted_domain_match, get_brand_impersonation_match

MODEL_PATH = Path(__file__).resolve().parent / "models" / "phishsheild_model.joblib"

def load_model(path: Path = MODEL_PATH):
    if not path.exists():
        raise FileNotFoundError(f"Trained model not found at {path}. Run backend/train_model.py first.")
    artifact = joblib.load(path)
    if artifact.get("feature_names") != FEATURE_NAMES:
        raise RuntimeError("Model feature schema does not match current feature extractor; retrain the model.")
    return artifact

def predict_url(url: str, artifact=None) -> dict:
    artifact = artifact or load_model()
    features = extract_url_features(url)
    X = pd.DataFrame([[features[name] for name in FEATURE_NAMES]], columns=FEATURE_NAMES)
    model = artifact["model"]
    predicted_label = int(model.predict(X)[0])
    phishing_probability = float(model.predict_proba(X)[0][list(model.classes_).index(0)])
    importances = getattr(model, "feature_importances_", [])
    # TreeSHAP explains this individual prediction in the model's phishing
    # probability space. Class 0 is the project's phishing class.
    explainer = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(X)
    if getattr(shap_values, "ndim", 0) == 3:
        phishing_values = shap_values[0, :, list(model.classes_).index(0)]
    elif getattr(shap_values, "ndim", 0) == 2:
        phishing_values = shap_values[0]
    else:
        raise RuntimeError(f"Unexpected SHAP output shape: {getattr(shap_values, 'shape', None)}")
    expected = explainer.expected_value
    if hasattr(expected, "__len__"):
        base_value = float(expected[list(model.classes_).index(0)])
    else:
        base_value = float(expected)
    shap_factors = [
        {
            "feature": name,
            "value": float(features[name]),
            "shap_value": float(value),
            "impact_percentage_points": float(value * 100.0),
        }
        for name, value in zip(FEATURE_NAMES, phishing_values)
    ]
    shap_factors.sort(key=lambda item: abs(item["shap_value"]), reverse=True)
    top_features = [
        {"feature": name, "importance": float(score), "value": float(features[name])}
        for name, score in sorted(zip(FEATURE_NAMES, importances), key=lambda item: item[1], reverse=True)[:5]
    ]
    canonical, hostname = canonicalize_url(url)
    trusted_domain = get_trusted_domain_match(hostname)
    trusted_domain_match = trusted_domain is not None
    brand_impersonation = get_brand_impersonation_match(hostname)
    # Preserve the raw Random Forest output and SHAP values. A separate,
    # transparent hostname heuristic raises the final risk when a complete
    # curated brand domain is embedded before a different registrable domain.
    if trusted_domain_match:
        final_phishing_probability = 0.0
        final_label = "trusted_platform_domain"
    elif brand_impersonation:
        final_phishing_probability = max(phishing_probability, 0.90)
        final_label = "suspicious_impersonation"
    else:
        final_phishing_probability = phishing_probability
        final_label = "phishing" if predicted_label == 0 else "legitimate"
    return {
        "url": url,
        "canonical_url": canonical,
        "label": final_label,
        "is_phishing": False if trusted_domain_match else predicted_label == 0,
        "phishing_probability": final_phishing_probability,
        "legitimate_probability": 1.0 - final_phishing_probability,
        "model_phishing_probability": phishing_probability,
        "trusted_domain_match": trusted_domain_match,
        "trusted_domain": trusted_domain,
        "brand_impersonation_match": brand_impersonation is not None,
        "impersonated_domain": brand_impersonation,
        "assessment_method": "trusted_domain_rule_plus_model" if trusted_domain_match else ("brand_impersonation_heuristic_plus_model" if brand_impersonation else "random_forest_model"),
        "assessment_note": (
            "This hostname matches a configured recognised platform domain. The final display score is overridden to 0%, "
            "but the underlying model score and SHAP explanation are retained for transparency. This is not a guarantee "
            "that every page, link, video, or user-generated item is safe."
            if trusted_domain_match else
            f"Warning: the hostname contains the complete {brand_impersonation['domain']} domain but is hosted under a different domain. This resembles brand impersonation. The final risk score is raised by a transparent hostname heuristic; the raw Random Forest score remains {phishing_probability:.1%}." if brand_impersonation else
            "Assessment is based on the URL-only ML model; its score is an estimate, not a guarantee."
        ),
        "model": artifact.get("champion", "unknown"),
        "top_global_features": top_features,
        "shap_explanation": {
            "method": "TreeSHAP",
            "explained_class": "phishing",
            "base_value": base_value,
            "predicted_value": phishing_probability,
            "contributions_sum": float(sum(item["shap_value"] for item in shap_factors)),
            "factors": shap_factors,
            "note": "SHAP contributions explain this URL's phishing probability relative to the model's expected output. Positive values raise the phishing score; negative values lower it. Contributions are model explanations, not causal proof."
        },
        "features": features,
        "explanation_note": "These are global model feature importances, not a causal explanation for this individual URL. The scores are model outputs, not verified real-world probabilities."
    }

if __name__ == "__main__":
    import argparse, json
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    args = parser.parse_args()
    print(json.dumps(predict_url(args.url), indent=2))
