"""Fake Capture QC adapter for tests: returns a fixed verdict and records what it saw."""

from edge.qc import QcResult, QcStatus


class FakeCaptureQc:
    def __init__(self, status: QcStatus = "passed", *causes: str) -> None:
        self.result = QcResult(status, causes, {"qc_engine": "fake", "causes": list(causes)})
        self.seen: list[tuple[bytes, bytes]] = []

    def evaluate(self, rgb: bytes, nir: bytes) -> QcResult:
        self.seen.append((rgb, nir))
        return self.result
