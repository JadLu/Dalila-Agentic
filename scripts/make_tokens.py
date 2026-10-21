"""Generate per-user access tokens for the shared server.

    python scripts/make_tokens.py 20

Prints one token per line (hand one to each user) and the single ACCESS_TOKENS
value to paste into the Railway variables.
"""

import secrets
import sys

count = int(sys.argv[1]) if len(sys.argv) > 1 else 20
tokens = [secrets.token_urlsafe(32) for _ in range(count)]

print("Tokens, one per user:\n")
print("\n".join(f"{i:>2}. {t}" for i, t in enumerate(tokens, 1)))
print("\nACCESS_TOKENS value for Railway:\n")
print(",".join(tokens))
