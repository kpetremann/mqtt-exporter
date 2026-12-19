"""Functional tests of series removal: Zigbee2MQTT renames and TTL expiry with labels."""

from unittest.mock import patch

import prometheus_client
import pytest
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties
from prometheus_client import generate_latest

from mqtt_exporter import main, settings


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    # pylama: ignore=W0212
    collectors = list(prometheus_client.REGISTRY._collector_to_names.keys())
    for collector in collectors:
        prometheus_client.REGISTRY.unregister(collector)
    main.prom_metrics = {}
    main.last_seen.clear()
    main.metric_refs.clear()

    monkeypatch.setattr(settings, "MQTT_EXPOSE_CLIENT_ID", False)
    monkeypatch.setattr(settings, "EXPOSE_LAST_SEEN", True)
    monkeypatch.setattr(settings, "MQTT_V5_PROTOCOL", False)
    monkeypatch.setattr(settings, "PARSE_MSG_PAYLOAD", True)
    monkeypatch.setattr(settings, "ZIGBEE2MQTT_AVAILABILITY", True)
    monkeypatch.setattr(settings, "MQTT_METRICS_EXPIRE_SECONDS", 60)
    monkeypatch.setattr(settings, "MAX_METRICS", 2000)
    main._create_msg_counter_metrics()


def _publish(mocker, topic, payload, properties=None):
    msg = mocker.Mock()
    msg.topic = topic
    msg.payload = payload
    msg.properties = properties
    main.expose_metrics(None, {"client_id": "client"}, msg)


def test_zigbee2mqtt_rename_removes_old_series(mocker):
    """A rename removes the series of the old device and its availability, not other devices."""
    _publish(mocker, "zigbee2mqtt/garage", '{"temperature": 21}')
    _publish(mocker, "zigbee2mqtt/garage/availability", '{"state": "online"}')
    _publish(mocker, "zigbee2mqtt/kitchen", '{"temperature": 19}')

    _publish(mocker, "zigbee2mqtt/bridge/request/device/rename", '{"data": {"from": "garage"}}')

    text = generate_latest().decode()
    assert 'mqtt_temperature{topic="zigbee2mqtt_garage"}' not in text
    assert 'mqtt_temperature_ts{topic="zigbee2mqtt_garage"}' not in text
    assert 'mqtt_zigbee_availability{topic="zigbee2mqtt_garage"}' not in text
    assert 'mqtt_temperature{topic="zigbee2mqtt_kitchen"}' in text
    assert "zigbee2mqtt/garage" not in main.metric_refs
    assert "zigbee2mqtt/garage/availability" not in main.metric_refs
    assert len(main.last_seen) == 1


def test_ttl_expiry_with_client_id_and_user_properties(mocker, monkeypatch):
    """TTL expiry removes series whose labels include the client ID and MQTTv5 properties."""
    monkeypatch.setattr(settings, "MQTT_EXPOSE_CLIENT_ID", True)
    monkeypatch.setattr(settings, "MQTT_V5_PROTOCOL", True)
    prometheus_client.REGISTRY.unregister(main.prom_msg_counter)
    main._create_msg_counter_metrics()

    properties = Properties(PacketTypes.PUBLISH)
    properties.UserProperty = [("room", "garage")]
    with patch.object(main.time, "time", return_value=1_000_000.0):
        _publish(mocker, "sensors/garage", '{"temperature": 21}', properties)

    text = generate_latest().decode()
    assert 'mqtt_temperature{client_id="client",room="garage",topic="sensors_garage"}' in text

    with patch.object(main.time, "time", return_value=1_000_000.0 + 120.0):
        main.metrics_ttl_sweep_once()

    text = generate_latest().decode()
    assert 'mqtt_temperature{client_id="client"' not in text
    assert 'mqtt_temperature_ts{client_id="client"' not in text
    assert main.last_seen == {}
    assert main.metric_refs == {}


def test_max_metrics_stops_nested_payload(mocker, monkeypatch):
    """Once the limit is reached, no metric is created for the rest of a nested payload."""
    monkeypatch.setattr(settings, "EXPOSE_LAST_SEEN", False)
    monkeypatch.setattr(settings, "MAX_METRICS", 1)

    _publish(mocker, "sensors/garage", '{"a": {"x": 1, "y": 2}, "b": 3}')

    assert list(main.prom_metrics) == [main.PromMetricId("mqtt_a_x")]
