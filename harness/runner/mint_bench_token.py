"""Mint a long-lived benchmark identity JWT for one benchmark tenant. dev.becos.ai or a private
benchmark stack only; never production.

Runs inside the memory backend's gateway container (on the dev server: `vonic-dev-gateway-1`),
where the gateway's settings and signing key already are; prints only the token to stdout so the
caller can capture it into an environment variable (never a file):

    export BENCH_SQLGLOT_TOKEN="$(docker exec -i vonic-dev-gateway-1 \
        python - --org-id "$BENCH_SQLGLOT_TENANT" --ttl-hours 72 < runner/mint_bench_token.py)"

The lifetime is set per token, not by changing the stack's OAUTH_JWT_TTL_SECONDS: one token must
outlive a whole chain (up to 10 tasks of up to an hour each, plus ingestion waits). Refuses to run
on a gateway whose issuer, login or authorization URL is a production becos.ai host (becos.ai or
any subdomain other than dev.becos.ai), and refuses an unknown org id.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from urllib.parse import urlparse

DEV_HOST = "dev.becos.ai"


def forbidden_host(url: str) -> bool:
    """Same rule as bench/memory.py: production becos hosts are refused, dev.becos.ai is allowed."""
    host = (urlparse(url).hostname or "").lower().rstrip(".") if "://" in (url or "") else (url or "").lower()
    return (host == "becos.ai" or host.endswith(".becos.ai")) and host != DEV_HOST


sys.path.insert(0, os.getcwd())   # the gateway image's /app

from app.auth.jwt_service import JwtService  # noqa: E402
from app.config.settings import GatewaySettings  # noqa: E402
from app.persistence.database import Database  # noqa: E402
from app.repositories.org_repo import OrgRepository  # noqa: E402


async def _org_exists(settings: GatewaySettings, org_id: str) -> bool:
    db = Database(settings.database_url)
    try:
        return await OrgRepository(db).get_by_id(org_id) is not None
    finally:
        await db.dispose()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org-id", required=True)
    parser.add_argument("--ttl-hours", type=float, default=72)
    parser.add_argument("--user-id", default="bench-agent")
    parser.add_argument("--email", default="bench-agent@bench.invalid")
    args = parser.parse_args()
    if not 1 <= args.ttl_hours <= 24 * 14:
        sys.exit("ttl-hours must be between 1 and 336")
    settings = GatewaySettings()
    for value in (settings.oauth_jwt_issuer, settings.app_login_url, settings.codecollab_authorization_url):
        if forbidden_host(value or ""):
            sys.exit("refusing: this gateway is configured for production becos.ai")
    service = JwtService.from_settings(settings)
    if service is None:
        sys.exit("no signing key configured on this gateway")
    if not asyncio.run(_org_exists(settings, args.org_id)):
        sys.exit("unknown org id; create the tenant first (scripts/manage_orgs.py add --slug ...)")
    long_lived = JwtService(private_key=service._private_key, key_id=settings.oauth_jwt_key_id,
                            issuer=settings.oauth_jwt_issuer, audience=settings.oauth_jwt_audience,
                            ttl_seconds=int(args.ttl_hours * 3600))
    issued = long_lived.issue_for(org_id=args.org_id, user_id=args.user_id, email=args.email, role="member")
    sys.stdout.write(issued.access_token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
