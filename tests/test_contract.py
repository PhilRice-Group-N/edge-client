import json
import re
from pathlib import Path

from pydantic import TypeAdapter

from edge.api.local.errors import ErrorResponse
from edge.api.local.fixtures import FIXTURE_MODELS
from edge.api.local.openapi import SNAPSHOT, canonical_schema
from edge.api.local.operations import EDGE_SERVICES_MAPPING


def test_snapshot_and_paths():
    assert SNAPSHOT.read_text() == canonical_schema()
    schema = json.loads(canonical_schema())
    assert schema["info"]["version"] == "0.4.0"
    assert schema["info"]["x-contract-status"] == "proposed"
    assert schema["info"]["x-accepted-version"] == "0.1.0"
    assert all(path.startswith("/local/") for path in schema["paths"])
    assert not any(
        server["url"].startswith(("http:", "https:")) for server in schema.get("servers", [])
    )


def test_all_typescript_methods_mapped():
    source = Path("kiosk-ui/src/services/types.ts").read_text()
    interface = source.split("export interface EdgeServices", 1)[1]
    areas = re.findall(r"^  (\w+):", interface, re.M)
    expected = set()
    for i, area in enumerate(areas):
        block = interface.split(f"  {area}:", 1)[1]
        if i + 1 < len(areas):
            block = block.split(f"  {areas[i + 1]}:", 1)[0]
        expected.update(f"{area}.{method}" for method in re.findall(r"\b(\w+)\([^\n]*?\):", block))
    assert expected == {row.service for row in EDGE_SERVICES_MAPPING}
    assert len(EDGE_SERVICES_MAPPING) == 19


def test_routes_have_mapping_and_error_schemas():
    schema = json.loads(canonical_schema())
    for row in EDGE_SERVICES_MAPPING:
        if row.transport == "client-local":
            assert row.service in {"settings.getTheme", "settings.setTheme"}
            assert row.path is None
            continue
        route = schema["paths"][row.path][row.method]
        assert route["operationId"] == row.operation_id
        assert route["x-edge-services"] == row.service
        for status, response in route["responses"].items():
            if int(status) >= 400:
                assert "ErrorResponse" in json.dumps(response)
                media = response["content"]["application/json"]
                for example in media.get("examples", {}).values():
                    ErrorResponse.model_validate(example["value"])
                if "example" in media:
                    ErrorResponse.model_validate(media["example"])
            elif row.operation_id in FIXTURE_MODELS:
                example = response["content"]["application/json"]["example"]
                TypeAdapter(FIXTURE_MODELS[row.operation_id]).validate_python(example)
