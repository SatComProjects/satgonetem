"""Project-scoped cleanup over GoNetEm gRPC."""

import logging

FORCE_CLOSE_TIMEOUT_SECONDS = 10.0


class GoNetEmCleanupMixin:
    """Bounded retry after a failed launch or graceful close."""

    def force_close_project(self) -> bool:
        """Reconnect if necessary and retain the project for retry on failure."""
        if self._request is None:
            self._close_transport()
            return True
        if not getattr(self._request, "id", ""):
            logging.warning("GoNetEmLauncher: project id is empty")
            self._close_transport()
            return False
        try:
            self._close_nodes(timeout=FORCE_CLOSE_TIMEOUT_SECONDS)
        except Exception as exc:
            logging.error("GoNetEmLauncher: force_close_project failed: %s", exc)
            return False
        self._close_transport()
        return True
