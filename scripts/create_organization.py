"""Onboard a learning center: create the organization and a one-time activation key for its first admin.

    python -m scripts.create_organization "Center name" [--days 7]
    python -m scripts.create_organization --org-id <uuid> [--days 7]    # new key for an existing center

The key is printed once and only its SHA-256 hash is stored: a lost key cannot be recovered, only reissued.
Inside docker-compose:  docker compose exec api python -m scripts.create_organization "Center name"
"""

import argparse
import asyncio
import uuid
from datetime import timedelta

from app import models  # noqa: F401
from app.core.config import get_settings
from app.core.security import generate_opaque_token, hash_token
from app.db.base import utcnow
from app.db.session import Database
from app.models import ActivationKey, Organization


async def main(name: str | None, org_id: uuid.UUID | None, days: int) -> None:
    db = Database(get_settings().database_url)
    try:
        async with db.sessionmaker() as session:
            if org_id is not None:
                organization = await session.get(Organization, org_id)
                if organization is None:
                    raise SystemExit(f"Organization {org_id} not found")
            else:
                organization = Organization(name=name)
                session.add(organization)
                await session.flush()

            raw_key = generate_opaque_token()
            session.add(
                ActivationKey(
                    organization_id=organization.id,
                    key_hash=hash_token(raw_key),
                    expires_at=utcnow() + timedelta(days=days),
                )
            )
            await session.commit()

            print(f"Organization:   {organization.name}")
            print(f"Id:             {organization.id}")
            print(f"Invite code:    {organization.invite_code}   (students join with it)")
            print(f"Activation key: {raw_key}")
            print(f"                one-time, for the first administrator, valid {days} days; shown only now")
    finally:
        await db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", nargs="?", help="name of a new learning center")
    parser.add_argument("--org-id", type=uuid.UUID, help="issue a new key for an existing center")
    parser.add_argument("--days", type=int, default=7, help="key lifetime in days (default 7)")
    args = parser.parse_args()
    if bool(args.name) == bool(args.org_id):
        parser.error("pass either a name or --org-id")
    asyncio.run(main(args.name, args.org_id, args.days))
