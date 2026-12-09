import json
import logging
import re

from app.core.config import settings

logger = logging.getLogger("fleet.evidence.pipeline")
_QUERY_TOKEN = re.compile(r'([?&]token=)[^&\s"]+')


class RedactMediaTokens(logging.Filter):
    """Keep existing query-based media authentication out of server logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _QUERY_TOKEN.sub(r"\1[redacted]", value) if isinstance(value, str) else value
                for value in record.args
            )
        return True


def evidence_trace(stage: str, **details) -> None:
    if settings.evidence_diagnostics:
        logger.info("%s", json.dumps({"stage": stage, **details}))

