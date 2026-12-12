"""The complete EdgeServices-to-transport mapping, including browser-local methods."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Operation:
    service: str
    method: str | None
    path: str | None
    transport: str = "http"

    @property
    def operation_id(self) -> str:
        return self.service.replace(".", "_")


EDGE_SERVICES_MAPPING = (
    Operation("device.getRegistration", "get", "/local/device/registration"),
    Operation("device.listRegions", "get", "/local/regions"),
    Operation("device.register", "post", "/local/device/register"),
    Operation("device.claim", "post", "/local/device/claim"),
    Operation("device.reset", "delete", "/local/device/registration"),
    Operation("capture.capturePair", "post", "/local/sessions/{sessionId}/pairs"),
    Operation("capture.onButtonPress", "get", "/local/capture/button-events"),
    Operation("sessions.create", "post", "/local/sessions"),
    Operation("sessions.deletePair", "delete", "/local/sessions/{sessionId}/pairs/{pairId}"),
    Operation("sessions.discard", "delete", "/local/sessions/{sessionId}"),
    Operation("submission.submit", "post", "/local/sessions/{sessionId}/submit"),
    Operation("training.capturePair", "post", "/local/training/pairs"),
    Operation("training.stats", "get", "/local/training/stats"),
    Operation("settings.getTheme", None, None, "client-local"),
    Operation("settings.setTheme", None, None, "client-local"),
    Operation("settings.getConfig", "get", "/local/settings/config"),
    Operation("settings.saveConfig", "patch", "/local/settings/config"),
    Operation("settings.localStats", "get", "/local/settings/local-stats"),
    Operation("sync.status", "get", "/local/sync/status"),
)
