# PhishSheild domain reputation list

The backend reads `backend/trusted_domains.json`. It is a small, manually maintained list of recognised platform domains, not a live reputation service and not a guarantee of safety.

## Add a domain

Add an entry with a registrable domain and a human-readable service name:

```json
{"domain": "example.com", "service": "Example", "category": "technology platform"}
```

Matching is boundary-aware: `www.example.com` matches `example.com`, but `example.com.attacker.test` and `notexample.com` do not. Avoid adding broad hosting platforms or domains where arbitrary users can create unrelated subdomains unless that risk is understood.

The raw Random Forest prediction and TreeSHAP explanation remain available. A domain-list match only adjusts the final display assessment; it does not prove that a particular page, account, download, or user-generated link is safe.
