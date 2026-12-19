"""Prometheus metrics built from MQTT payloads, and their expiry."""

import logging
import re
import threading
import time
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from prometheus_client import Counter, Gauge, validation

from mqtt_exporter import settings
from mqtt_exporter.exceptions import MaxMetricsReachedError

LOG = logging.getLogger("mqtt-exporter")


@dataclass(frozen=True)
class PromMetricId:
    name: str
    labels: tuple[str, ...] = ()

    @property
    def ts_id(self) -> "PromMetricId":
        """Id of the companion metric holding the timestamp of the last update."""
        return PromMetricId(f"{self.name}_ts", self.labels)


# A time series: its metric and its label values, in the order of the Gauge label names.
SeriesKey = tuple[PromMetricId, tuple[str, ...]]

# global variables
topic_series: dict[str, set[SeriesKey]] = defaultdict(set)  # MQTT topic -> series it feeds
prom_metrics: dict[PromMetricId, Gauge] = {}
message_counter: Counter | None = None

metrics_lock = threading.RLock()
# unix time of the last payload update of each series; only filled when TTL is enabled
last_seen: dict[SeriesKey, float] = {}


def remove_series(series: SeriesKey) -> None:
    """Remove a series and its timestamp companion (caller must hold metrics_lock)."""
    prom_metric_id, label_values = series
    for gauge_id in (prom_metric_id, prom_metric_id.ts_id):
        gauge = prom_metrics.get(gauge_id)
        if gauge is not None:
            gauge.remove(*label_values)
    last_seen.pop(series, None)


def _expire_stale_series() -> None:
    if settings.MQTT_METRICS_EXPIRE_SECONDS is None:
        return
    now = time.time()
    ttl = settings.MQTT_METRICS_EXPIRE_SECONDS
    stale = {series for series, ts in last_seen.items() if now - ts >= ttl}
    for series in stale:
        remove_series(series)
        LOG.debug("expired stale metric series %s", series)

    for topic in list(topic_series):
        topic_series[topic] -= stale
        if not topic_series[topic]:
            del topic_series[topic]


def _metrics_ttl_sweep_loop() -> None:
    interval = settings.expiry_sweep_interval()
    while True:
        try:
            with metrics_lock:
                _expire_stale_series()
        except Exception:
            LOG.exception("metric TTL sweep failed")
        time.sleep(interval)


def metrics_ttl_sweep_once() -> None:
    """Run a single TTL sweep (used by tests)."""
    with metrics_lock:
        _expire_stale_series()


def start_metrics_ttl_sweep_thread() -> None:
    if settings.MQTT_METRICS_EXPIRE_SECONDS is None:
        return
    t = threading.Thread(target=_metrics_ttl_sweep_loop, name="mqtt-exporter-ttl", daemon=True)
    t.start()
    LOG.info(
        "metric TTL enabled: expire after %s s, sweep every %s s",
        settings.MQTT_METRICS_EXPIRE_SECONDS,
        settings.expiry_sweep_interval(),
    )


def create_msg_counter_metrics() -> None:
    global message_counter  # noqa: PLW0603
    if settings.MQTT_EXPOSE_CLIENT_ID:
        message_counter = Counter(  # noqa: PLW0603
            f"{settings.PREFIX}message_total",
            "Counter of received messages",
            [settings.TOPIC_LABEL, "client_id"],
        )
    else:
        message_counter = Counter(  # noqa: PLW0603
            f"{settings.PREFIX}message_total",
            "Counter of received messages",
            [settings.TOPIC_LABEL],
        )


def _normalize_prometheus_metric_name(prom_metric_name: str) -> str:
    """Transform an invalid prometheus metric to a valid one.

    https://prometheus.io/docs/concepts/data_model/#metric-names-and-labels
    """
    if validation.METRIC_NAME_RE.match(prom_metric_name):
        return prom_metric_name

    # clean invalid characters
    prom_metric_name = re.sub(r"[^a-zA-Z0-9_:]", "", prom_metric_name)

    # ensure to start with valid character
    if not re.match(r"^[a-zA-Z_:]", prom_metric_name):
        prom_metric_name = ":" + prom_metric_name

    return prom_metric_name


def normalize_prometheus_metric_label_name(prom_metric_label_name: str) -> str:
    """Transform an invalid prometheus metric to a valid one.

    https://prometheus.io/docs/concepts/data_model/#metric-names-and-labels
    """
    # clean invalid characters
    prom_metric_label_name = re.sub(r"[^a-zA-Z0-9_]", "", prom_metric_label_name)

    # ensure to start with valid character
    if not re.match(r"^[a-zA-Z_]", prom_metric_label_name):
        prom_metric_label_name = "_" + prom_metric_label_name
    if prom_metric_label_name.startswith("__"):
        prom_metric_label_name = prom_metric_label_name[1:]

    return prom_metric_label_name


def _create_prometheus_metric(prom_metric_id: PromMetricId) -> None:
    """Create Prometheus metric if does not exist."""
    with metrics_lock:
        if prom_metric_id in prom_metrics:
            return

        if settings.MAX_METRICS > 0 and len(prom_metrics) >= settings.MAX_METRICS:
            raise MaxMetricsReachedError(
                f"metric limit reached ({settings.MAX_METRICS}): cannot create new metric {prom_metric_id}"
            )

        labels = [settings.TOPIC_LABEL]
        if settings.MQTT_EXPOSE_CLIENT_ID:
            labels.append("client_id")
        labels.extend(prom_metric_id.labels)

        prom_metrics[prom_metric_id] = Gauge(
            prom_metric_id.name, "metric generated from MQTT message.", labels
        )
        if settings.EXPOSE_LAST_SEEN:
            ts_metric_id = prom_metric_id.ts_id
            prom_metrics[ts_metric_id] = Gauge(
                ts_metric_id.name, "timestamp of metric generated from MQTT message.", labels
            )

        LOG.info("creating prometheus metric: %s", prom_metric_id)


def _add_prometheus_sample(series: SeriesKey, metric_value: float, original_topic: str) -> None:
    """Set the value of a series, creating its metric if needed."""
    prom_metric_id, label_values = series
    with metrics_lock:
        _create_prometheus_metric(prom_metric_id)
        prom_metrics[prom_metric_id].labels(*label_values).set(metric_value)
        topic_series[original_topic].add(series)

        if settings.EXPOSE_LAST_SEEN:
            prom_metrics[prom_metric_id.ts_id].labels(*label_values).set(int(time.time()))

        if settings.MQTT_METRICS_EXPIRE_SECONDS is not None:
            last_seen[series] = time.time()

    LOG.debug("new value for %s: %s", prom_metric_id, metric_value)


def _parse_metric(value: Any) -> float:
    """Attempt to parse the value and extract a number out of it.

    Note that `value` is untrusted input at this point.

    Raise ValueError is the value can't be parsed.
    """
    if isinstance(value, (int, float)):
        return value

    if isinstance(value, bytes):
        value = value.decode()

    if isinstance(value, str):
        value = value.upper()

        # Handling of switches whose state is reported as ON/OFF
        if value in settings.STATE_VALUES:
            return settings.STATE_VALUES[value]

        # Last ditch effort, we got a string, let's try to cast it
        return float(value)

    # We were not able to extract anything, let's bubble it up.
    raise ValueError(f"Can't parse '{value}' to a number.")


def _flatten_payload(payload: dict[Any, Any], prefix: str = "") -> Iterator[tuple[str, float]]:
    """Yield (name, value) for each number in the payload, walking nested dicts and lists."""
    for key, value in payload.items():
        if isinstance(value, list):
            LOG.debug("parsing list %s: %s", key, value)
            yield from _flatten_payload(dict(enumerate(value)), f"{prefix}{key}_")
            continue

        if isinstance(value, dict):
            LOG.debug("parsing dict %s: %s", key, value)
            yield from _flatten_payload(value, f"{prefix}{key}_")
            continue

        try:
            yield f"{prefix}{key}", _parse_metric(value)
        except ValueError as err:
            LOG.debug("Failed to convert %s: %s", key, err)


def _prometheus_metric_name(name: str) -> str:
    """Build a valid Prometheus metric name from a payload key path."""
    prom_metric_name = (
        f"{settings.PREFIX}{name}".replace(".", "")
        .replace(" ", "_")
        .replace("-", "_")
        .replace("/", "_")
    )
    prom_metric_name = re.sub(r"\((.*?)\)", "", prom_metric_name)
    return _normalize_prometheus_metric_name(prom_metric_name)


def parse_metrics(
    payload: dict[Any, Any],
    topic: str,
    original_topic: str,
    client_id: str,
    labels: dict[str, str] | None = None,
) -> None:
    """Expose each number found in the payload as a Prometheus series."""
    if labels is None:
        labels = {}
    label_keys = tuple(sorted(labels))

    label_values = [topic]
    if settings.MQTT_EXPOSE_CLIENT_ID:
        label_values.append(client_id)
    label_values.extend(labels[key] for key in label_keys)

    for name, metric_value in _flatten_payload(payload):
        prom_metric_id = PromMetricId(_prometheus_metric_name(name), label_keys)
        try:
            _add_prometheus_sample(
                (prom_metric_id, tuple(label_values)), metric_value, original_topic
            )
        except (ValueError, MaxMetricsReachedError) as error:
            LOG.error("unable to create prometheus metric '%s': %s", prom_metric_id, error)
            return
