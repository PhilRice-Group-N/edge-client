"""Seed a throwaway api-server database for the edge sync end-to-end run (EDGE-M2-02 #13).

Runs with api-server's own code (its image or venv, working directory = its checkout), never
in the edge venv:

    python api_server_seed.py sqlite:////app/var/api.db <pepper>

It migrates the database to head and adds the same synthetic rows api-server's edge sync tests
seed (``tests/capture_support.py``): an admin, two samples, an active device with a credential
and a second device whose credential is revoked. It prints them as JSON on stdout. It refuses
anything but SQLite: never point it at a shared database.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path.cwd()))  # the api-server checkout

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from app.db.engine import create_db_engine  # noqa: E402
from app.models.capture import Device, Sample  # noqa: E402
from app.models.identity import User  # noqa: E402
from app.services.device_credentials import DeviceCredentialService  # noqa: E402

NOW = datetime.now(UTC)


def main(db_url: str, pepper: str) -> None:
    if not db_url.startswith("sqlite:///"):
        sys.exit("refusing a non-SQLite database: this seeds synthetic data")
    config = Config(str(Path.cwd() / "alembic.ini"))
    config.set_main_option("script_location", str(Path.cwd() / "alembic"))
    config.attributes["database_url"] = db_url
    command.upgrade(config, "head")

    admin, device, revoked = uuid4(), uuid4(), uuid4()
    sample, training = uuid4(), uuid4()
    engine = create_db_engine(db_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                User.__table__.insert().values(
                    id=admin,
                    auth_user_id=uuid4(),
                    display_name="Synthetic admin (edge e2e)",
                    role="admin",
                    is_active=True,
                    creation_source="bootstrap",
                    bootstrap_slot=1,
                    created_by_user_id=None,
                    created_at=NOW,
                    updated_at=NOW,
                    deactivated_at=None,
                    deactivated_by_user_id=None,
                    version=1,
                )
            )
            for sample_id, code in ((sample, "E2E-SESSION"), (training, "E2E-TRAINING")):
                connection.execute(
                    Sample.__table__.insert().values(
                        id=sample_id,
                        sample_code=code,
                        cultivar_id=None,
                        is_pilot=True,
                        provenance_note="synthetic edge e2e",
                        created_by_user_id=admin,
                        created_at=NOW,
                        archived_at=None,
                    )
                )
            for device_id in (device, revoked):
                connection.execute(
                    Device.__table__.insert().values(
                        id=device_id,
                        display_name="Synthetic edge e2e device",
                        hardware_profile="legacy_rpi_noir",
                        hal_mode="replay",
                        status="active",
                        registered_by_user_id=admin,
                        created_at=NOW,
                        last_seen_at=None,
                        retired_at=None,
                    )
                )
        service = DeviceCredentialService(engine, pepper)
        _, token = service.issue(device, admin)
        revoked_credential, revoked_token = service.issue(revoked, admin)
        service.revoke(revoked, revoked_credential, admin)
    finally:
        engine.dispose()
    print(
        json.dumps(
            {
                "device_id": str(device),
                "token": token,
                "revoked_device_id": str(revoked),
                "revoked_token": revoked_token,
                "sample_id": str(sample),
                "training_sample_id": str(training),
            }
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
