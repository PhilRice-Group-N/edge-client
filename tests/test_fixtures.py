from pydantic import TypeAdapter

from edge.api.local.fixtures import FIXTURE_MODELS, fixture
from edge.api.local.schemas import CapturePair, Session


def test_all_fixtures_validate():
    for operation_id, model in FIXTURE_MODELS.items():
        TypeAdapter(model).validate_python(fixture(operation_id))


def test_media_links():
    pairs = []
    for operation_id in FIXTURE_MODELS:
        obj = fixture(operation_id)
        if isinstance(obj, CapturePair):
            pairs.append(obj)
        if isinstance(obj, Session):
            pairs.extend(obj.pairs)
    for pair in pairs:
        assert pair.source == "synthetic"
        for url in (pair.rgb_url, pair.nir_url):
            # Example links only: served media is tested in test_routes.
            assert url.startswith("/local/media/")
