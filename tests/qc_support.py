"""Fake Capture QC adapter for tests: returns a fixed verdict."""

from edge.qc import QcResult, QcStatus


class FakeCaptureQc:
    def __init__(self, status: QcStatus = "passed", *causes: str) -> None:
        self.result = QcResult(status, causes, {"qc_engine": "fake", "causes": list(causes)})

    def evaluate(self, rgb: bytes, nir: bytes, *, capture_source: str) -> QcResult:
        return self.result
