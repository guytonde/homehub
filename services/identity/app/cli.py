"""Admin commands, run inside the identity container.

There's no public sign-up, so the first account comes from here:

    docker compose exec identity python -m app.cli new-family "The Smiths"

That prints an invite link. Whoever opens it first becomes the family's owner.
"""

import argparse

from app.config import settings
from app.db import _sessionmaker
from app.invites import create_invite, invite_link
from app.models import Family


def new_family(name: str) -> None:
    with _sessionmaker()() as db:
        family = Family(name=name)
        db.add(family)
        db.flush()
        token = create_invite(db, family.id, created_by=None)
        db.commit()
    print(f"Created family {name!r} ({family.id})")
    days = settings().invite_ttl.days
    print(f"Owner invite, good for one person for {days} days:\n  {invite_link(token)}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    nf = sub.add_parser("new-family", help="create a family and print its owner invite")
    nf.add_argument("name")
    args = parser.parse_args()
    if args.command == "new-family":
        new_family(args.name)


if __name__ == "__main__":
    main()
