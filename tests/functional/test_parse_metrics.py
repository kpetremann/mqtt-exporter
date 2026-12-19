"""Functional tests of metrics parsing."""

from mqtt_exporter import metrics
from mqtt_exporter.metrics import PromMetricId, parse_metrics


def test_parse_metrics__nested_with_dash_in_metric_name():
    """Test metrics parsing when dash in metric name.

    seen with tasmota + multiple DS18B20 sensors.

    refers to test_parse_message__nested_with_dash_in_metric_name()
    """
    original_topic = "tele/balcony/SENSOR"
    parsed_topic = "tele_balcony_SENSOR"
    parsed_payload = {
        "Time": "2022-07-01T21:21:17",
        "DS18B20-1": {"Id": "022EDB070007", "Temperature": 15.9},
        "DS18B20-2": {"Id": "0316A279C254", "Temperature": 6.9},
        "TempUnit": "C",
    }

    parse_metrics(parsed_payload, parsed_topic, original_topic, "dummy_client_id")


def test_metrics_escaping():
    """Verify that all keys are escaped properly."""
    metrics.prom_metrics = {}
    metrics.last_seen.clear()
    metrics.topic_series.clear()
    original_topic = "test/topic"
    parsed_topic = "test_topic"
    parsed_payload = {
        "test_value/a": 42,
        "test_value-b": 37,
        "test_value c": 13,
    }
    metrics.parse_metrics(parsed_payload, parsed_topic, original_topic, "dummy_client_id")

    assert PromMetricId("mqtt_test_value_a") in metrics.prom_metrics
    assert PromMetricId("mqtt_test_value_b") in metrics.prom_metrics
    assert PromMetricId("mqtt_test_value_c") in metrics.prom_metrics


def test_parse_metrics__value_is_list():
    """Verify if list recursion works properly."""
    metrics.prom_metrics = {}
    metrics.last_seen.clear()
    metrics.topic_series.clear()
    original_topic = "test/topic"
    parsed_topic = "test_topic"
    parsed_payload = {"test_value": [1, 2]}
    metrics.parse_metrics(parsed_payload, parsed_topic, original_topic, "dummy_client_id")
    assert PromMetricId("mqtt_test_value_0") in metrics.prom_metrics
    assert PromMetricId("mqtt_test_value_1") in metrics.prom_metrics
