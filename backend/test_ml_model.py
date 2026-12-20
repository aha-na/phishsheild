"""Regression checks for URL canonicalisation and brand-token handling."""
from ml_model import canonicalize_url, extract_url_features

def test_www_and_root_share_features():
    assert extract_url_features("https://google.com") == extract_url_features("https://www.google.com")
    assert extract_url_features("https://microsoft.com") == extract_url_features("https://www.microsoft.com")

def test_brand_names_are_not_suspicious_tokens():
    assert extract_url_features("https://microsoft.com")["suspicious_token_count"] == 0
    assert extract_url_features("https://amazon.com")["suspicious_token_count"] == 0

def test_suspicious_path_is_still_detected():
    features = extract_url_features("http://paypal-login-security.example.com/account/verify")
    assert features["suspicious_token_count"] >= 3


def test_curated_domain_reputation_and_boundary_matching():
    from ml_model import canonicalize_url, is_trusted_platform_domain, get_trusted_domain_match
    trusted = [
        "https://nodejs.org/en/download",
        "https://www.nodejs.org/en/download",
        "https://github.com/openai",
        "https://www.microsoft.com",
        "https://youtube.com/watch?v=abc123",
        "https://www.youtube.com/watch?v=abc123",
        "https://m.youtube.com/watch?v=abc123",
        "https://youtu.be/abc123",
    ]
    untrusted = [
        "https://nodejs.org.evil.example/download",
        "https://fakegithub.com",
        "https://github.com.evil.example",
        "https://youtube.com.evil.example/watch?v=abc123",
        "https://notyoutube.com/watch?v=abc123",
        "https://youtube-login.example/watch?v=abc123",
    ]
    for url in trusted:
        _, host = canonicalize_url(url)
        assert is_trusted_platform_domain(host), url
        assert get_trusted_domain_match(host) is not None, url
    for url in untrusted:
        _, host = canonicalize_url(url)
        assert not is_trusted_platform_domain(host), url
        assert get_trusted_domain_match(host) is None, url

if __name__ == "__main__":
    test_www_and_root_share_features()
    test_brand_names_are_not_suspicious_tokens()
    test_suspicious_path_is_still_detected()
    test_curated_domain_reputation_and_boundary_matching()
    test_brand_domain_embedded_in_attacker_hostname_is_flagged()
    print("All PhishSheild ML regression checks passed.")



def test_brand_domain_embedded_in_attacker_hostname_is_flagged():
    from ml_model import canonicalize_url, get_brand_impersonation_match
    _, host = canonicalize_url("https://nodejs.org.attacker.example/")
    match = get_brand_impersonation_match(host)
    assert match is not None
    assert match["domain"] == "nodejs.org"
    for url in ["https://nodejs.org/en/download", "https://www.nodejs.org/en/download", "https://fakegithub.com", "https://attacker.example"]:
        _, host = canonicalize_url(url)
        assert get_brand_impersonation_match(host) is None
