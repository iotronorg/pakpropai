import logging
import math
import time
from datetime import date
from typing import Optional

logger = logging.getLogger(__name__)

_TRACKED_ROUTES = [
    "whatsapp.webhook",
    "celery.process_whatsapp",
    "celery.sync_platform",
    "postgres.transaction_lock",
    "meta.outbound_payload",
]
_LATENCY_TTL = 86400             # error counters (per day)
# FBG-129: latency samples live in a set scored by time (member "<ts>:<duration_ms>:<nonce>"), so a window
# is a ZRANGEBYSCORE and percentiles are taken over the durations in it. A new key name keeps the old
# duration-in-score samples out of the figures.
_LATENCY_KEY = "otel:latency:v2:{route}"
_LATENCY_RETENTION_S = 30 * 86400        # longest window `traces/?hours=` allows (720 h)
_LATENCY_MAX_SAMPLES = 50_000            # per route; oldest dropped first
_EMPTY = {"p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "sample_count": 0}


def _durations(r, route: str, hours: int) -> list[float]:
    """Durations (ms) of the samples recorded in the last ``hours``, sorted ascending."""
    since = time.time() - hours * 3600
    out = []
    for member in r.zrangebyscore(_LATENCY_KEY.format(route=route), since, "+inf"):
        try:
            out.append(float((member.decode() if isinstance(member, bytes) else member).split(":")[1]))
        except (IndexError, ValueError):
            continue
    out.sort()
    return out


def _pick(durations: list[float], pct: float) -> float:
    """Nearest-rank percentile of sorted durations."""
    if not durations:
        return 0.0
    return round(durations[max(0, math.ceil(pct * len(durations)) - 1)], 2)


def _redis():
    from django.core.cache import caches
    try:
        return caches["default"].client.get_client()
    except Exception:
        import redis as _redis_lib
        from django.conf import settings
        url = getattr(settings, "CELERY_BROKER_URL", "redis://localhost:6379/0")
        return _redis_lib.from_url(url)


class MetricsCollector:

    @staticmethod
    def get_error_distribution(org_id: Optional[str] = None, hours: int = 24) -> dict:
        try:
            r = _redis()
            today = date.today().isoformat()
            raw = r.hgetall(f"otel:errors:{today}")
            return {k.decode(): int(v) for k, v in raw.items()}
        except Exception:
            logger.warning("MetricsCollector.get_error_distribution failed", exc_info=True)
            return {}

    @staticmethod
    def get_dlq_depth() -> int:
        """FBG-129: messages waiting in the WhatsApp inbound dead-letter list (retries exhausted)."""
        try:
            from apps.whatsapp.inbound_resilience import dead_letter_count
            return dead_letter_count()
        except Exception:
            logger.warning("MetricsCollector.get_dlq_depth failed", exc_info=True)
            return 0

    @staticmethod
    def get_reserved_tasks() -> int:
        """Celery tasks workers have taken but not started (what ``dlq_depth`` used to report)."""
        try:
            from celery import current_app
            reserved = current_app.control.inspect(timeout=1.0).reserved() or {}
            return sum(len(v) for v in reserved.values())
        except Exception:
            logger.warning("MetricsCollector.get_reserved_tasks failed", exc_info=True)
            return 0

    @staticmethod
    def get_p99_latencies(hours: int = 24) -> dict:
        results = {}
        try:
            r = _redis()
            for route in _TRACKED_ROUTES:
                try:
                    results[route] = _pick(_durations(r, route, hours), 0.99)
                except Exception:
                    results[route] = 0.0
        except Exception:
            logger.warning("MetricsCollector.get_p99_latencies failed", exc_info=True)
        return results

    @staticmethod
    def get_active_connections() -> dict:
        result = {"websocket": 0, "celery_workers": 0, "redis": 0, "postgres": 0}
        try:
            r = _redis()
            result["redis"] = len(r.client_list())
        except Exception:
            pass
        try:
            from celery import current_app
            inspector = current_app.control.inspect(timeout=1.0)
            active = inspector.active() or {}
            result["celery_workers"] = sum(len(v) for v in active.values())
        except Exception:
            pass
        try:
            from django.db import connection
            with connection.cursor() as c:
                c.execute("SELECT count(*) FROM pg_stat_activity")
                result["postgres"] = c.fetchone()[0]
        except Exception:
            pass
        return result

    @staticmethod
    def record_latency(route: str, duration_ms: float) -> None:
        try:
            import secrets
            r = _redis()
            key = _LATENCY_KEY.format(route=route)
            now = time.time()
            pipe = r.pipeline()
            pipe.zadd(key, {f"{now:.6f}:{float(duration_ms)}:{secrets.token_hex(4)}": now})
            pipe.zremrangebyscore(key, "-inf", now - _LATENCY_RETENTION_S)
            pipe.zremrangebyrank(key, 0, -_LATENCY_MAX_SAMPLES - 1)
            pipe.expire(key, _LATENCY_RETENTION_S)
            pipe.execute()
        except Exception:
            logger.warning("MetricsCollector.record_latency failed", exc_info=True)

    @staticmethod
    def record_error(status_code: int, error_type: str) -> None:
        try:
            r = _redis()
            today = date.today().isoformat()
            key = f"otel:errors:{today}"
            field = f"{error_type}:{status_code}"
            r.hincrby(key, field, 1)
            r.expire(key, _LATENCY_TTL)
        except Exception:
            logger.warning("MetricsCollector.record_error failed", exc_info=True)

    @staticmethod
    def get_percentiles(route: str, hours: int = 24) -> dict:
        """P50/P95/P99 of one route's durations recorded in the last ``hours`` (FBG-129)."""
        try:
            durations = _durations(_redis(), route, hours)
            if not durations:
                return dict(_EMPTY)
            return {"p50_ms": _pick(durations, 0.50), "p95_ms": _pick(durations, 0.95),
                    "p99_ms": _pick(durations, 0.99), "sample_count": len(durations)}
        except Exception:
            logger.warning("MetricsCollector.get_percentiles failed", exc_info=True)
            return dict(_EMPTY)
