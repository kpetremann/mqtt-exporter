"""Normalization of MQTT topics and payloads from the supported integrations."""

import json
import logging
from typing import Any

from paho.mqtt.properties import Properties

from mqtt_exporter import settings
from mqtt_exporter.metrics import normalize_prometheus_metric_label_name

LOG = logging.getLogger("mqtt-exporter")

ZIGBEE2MQTT_AVAILABILITY_SUFFIX = "/availability"


def _normalize_name_in_topic_msg(topic: str, payload: Any) -> tuple[str, Any]:
    """Normalize message to classic topic payload format.

    Used when payload is containing only the value, and the sensor metric name is in the topic.

    Used for:
    - Shelly sensors
    - Custom integration with single value

    Warning: only support when the last item in the topic is the actual metric name

    Example:
    Shelly integrated topic and payload differently than usually (Aqara)
    * topic: shellies/room/sensor/temperature
    * payload: 20.00
    """
    parts = topic.split("/")
    payload_dict: dict[str, Any] = {}

    # Shellies format
    try:
        if settings.KEEP_FULL_TOPIC:  # options instead of hardcoded length
            topic = "/".join(parts[:-1]).lower()
        else:
            topic = f"{parts[0]}/{parts[1]}".lower()

        payload_dict = {parts[-1]: payload}  # usually the last element is the type of sensor
    except IndexError:
        pass

    return topic, payload_dict


def _normalize_zwave2mqtt_format(topic: str, payload: Any) -> tuple[str, Any]:
    """Normalize zwave2mqtt format.

    Example:
    zwave/BackRoom/Multisensor/sensor_multilevel/endpoint_0/Air_temperature
    zwave/Stereo/PowerStrip/status

    Only supports named topics or at least when endpoint_ is defined:
    <mqtt_prefix>/<?node_location>/<node_name>/<class_name>/<endpoint>/<propertyName>/<propertyKey>
    """
    if "node_info" in topic or "endpoint_" not in topic:
        return topic, {}

    if not isinstance(payload, dict) or "value" not in payload:
        return topic, {}

    parts = topic.split("/")

    # the endpoint location permits to differentiate the properties from the sensor ID
    properties_index = [i for i, k in enumerate(parts) if k.startswith("endpoint_")][0] + 1

    topic = "/".join(parts[:properties_index]).lower()
    properties = "_".join(parts[properties_index:])
    payload_dict = {properties.lower(): payload["value"]}

    return topic, payload_dict


def _normalize_esphome_format(topic: str, payload: Any) -> tuple[str, Any]:
    """Normalize esphome format.

    Example:
    esphome/sensor/temperature/state

    Only supports default state_topic:
    <topic_prefix>/<component_type>/<component_name>/state
    """
    parts = topic.split("/")

    topic = f"{parts[0].lower()}/{parts[1].lower()}"
    payload_dict = {parts[-2]: payload}
    return topic, payload_dict


def _normalize_hubitat_format(topic: str, payload: Any) -> tuple[str, Any]:
    """Normalize hubitat format.

    Example:
    hubitat/hub1/some room/temperature/value
    """
    parts = topic.split("/")

    if len(parts) < 3:
        return topic, payload

    topic = f"{parts[0].lower()}_{parts[1].lower()}_{parts[2].lower()}"
    payload_dict = {parts[-2]: payload}
    return topic, payload_dict


def _normalize_meshtastic_format(topic: str, payload: Any) -> tuple[str, Any]:
    """Normalize Meshtastic message.

    i.e. msh/EU_868/2/json/LongFast/!ba0dd62c
    doc: https://meshtastic.org/docs/software/integrations/mqtt/#mqtt-topics
    """
    if not isinstance(payload, dict) or "from" not in payload:
        LOG.warning("missing 'from' in meshtastic payload")
        return topic, payload

    if "json" not in topic:
        LOG.warning("Meshtastic protobuf not supported")
        return topic, payload

    if "payload" not in payload:
        LOG.warning("missing 'payload' in meshtastic payload")
        return topic, payload

    parts = topic.split("/")
    if len(parts) == 6:
        topic = f"{parts[1].lower()}_{parts[5].lower().strip('!')}"

    topic = f"{topic}/{payload['from']}"
    payload = payload["payload"]
    return topic, payload


def _is_esphome_topic(topic: str) -> bool:
    for prefix in settings.ESPHOME_TOPIC_PREFIXES:
        if prefix and topic.startswith(prefix):
            return True

    return False


def _is_hubitat_topic(topic: str) -> bool:
    for prefix in settings.HUBITAT_TOPIC_PREFIXES:
        if prefix and topic.startswith(prefix):
            return True

    return False


def parse_message(
    raw_topic: str, raw_payload: str | bytes | bytearray
) -> tuple[str, dict[Any, Any]] | tuple[None, None]:
    """Parse topic and payload to have exposable information."""
    # parse MQTT payload
    try:
        if not isinstance(raw_payload, str):
            raw_payload = raw_payload.decode(json.detect_encoding(raw_payload))
    except UnicodeDecodeError as err:
        LOG.debug('encountered undecodable payload: "%s" (%s)', raw_payload, err)
        return None, None

    payload: Any
    if raw_payload in settings.STATE_VALUES:
        payload = settings.STATE_VALUES[raw_payload]
    else:
        try:
            payload = json.loads(raw_payload)
        except json.JSONDecodeError as err:
            LOG.debug('failed to parse payload as JSON: "%s" (%s)', raw_payload, err)
            return None, None

    if raw_topic.startswith(settings.ZWAVE_TOPIC_PREFIX):
        topic, payload = _normalize_zwave2mqtt_format(raw_topic, payload)
    elif raw_topic.startswith(settings.MESHTASTIC_TOPIC_PREFIX):
        topic, payload = _normalize_meshtastic_format(raw_topic, payload)
    elif _is_hubitat_topic(raw_topic):
        topic, payload = _normalize_hubitat_format(raw_topic, payload)
    elif _is_esphome_topic(raw_topic):
        topic, payload = _normalize_esphome_format(raw_topic, payload)
    elif not isinstance(payload, dict):
        topic, payload = _normalize_name_in_topic_msg(raw_topic, payload)
    else:
        topic = raw_topic

    # handle device availability (only support non-legacy mode)
    if settings.ZIGBEE2MQTT_AVAILABILITY:
        is_availability = topic.endswith(ZIGBEE2MQTT_AVAILABILITY_SUFFIX)
        if is_availability and isinstance(payload, dict) and "state" in payload:
            # move availability suffix added by Zigbee2MQTT from topic to payload
            # the goal is to have this kind of metric:
            #   mqtt_zigbee_availability{sensor="zigbee2mqtt_garage"} = 1.0
            topic = topic[: -len(ZIGBEE2MQTT_AVAILABILITY_SUFFIX)]
            payload = {"zigbee_availability": payload["state"]}

    # parse MQTT topic
    try:
        # handle nested topic
        topic = topic.replace("/", "_")
    except UnicodeDecodeError:
        LOG.debug('encountered undecodable topic: "%s"', raw_topic)
        return None, None

    # handle unconverted payload
    if not isinstance(payload, dict):
        LOG.debug('failed to parse: topic "%s" payload "%s"', raw_topic, payload)
        return None, None

    return topic, payload


def parse_properties(properties: Properties | None) -> dict[str, str]:
    """Convert MQTTv5 properties to a dict."""
    user_properties = getattr(properties, "UserProperty", [])
    return {normalize_prometheus_metric_label_name(key): value for key, value in user_properties}
