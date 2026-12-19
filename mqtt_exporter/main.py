#!/usr/bin/env python3
"""MQTT exporter."""

import argparse
import fnmatch
import json
import logging
import signal
import ssl
import sys

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
from prometheus_client import REGISTRY, generate_latest, start_http_server

from mqtt_exporter import message, metrics, settings

logging.basicConfig(level=settings.LOG_LEVEL)
LOG = logging.getLogger("mqtt-exporter")


def on_connect(client, _, __, reason_code, properties):
    """Store the client ID and subscribe to the topics (callback)."""
    user_data = {"client_id": settings.MQTT_CLIENT_ID}
    if not settings.MQTT_CLIENT_ID and settings.MQTT_V5_PROTOCOL:
        user_data["client_id"] = properties.AssignedClientIdentifier

    client.user_data_set(user_data)

    for s in settings.TOPIC.split(","):
        LOG.info('subscribing to "%s"', s)
        client.subscribe(s)
    if reason_code != mqtt.CONNACK_ACCEPTED:
        LOG.error("MQTT %s", mqtt.connack_string(reason_code))


def _zigbee2mqtt_rename(msg):
    """Remove the series of a renamed Zigbee2MQTT device."""
    payload = json.loads(msg.payload)
    old_topic = f"zigbee2mqtt/{payload['data']['from']}"
    old_topics = [old_topic]
    if settings.ZIGBEE2MQTT_AVAILABILITY:
        old_topics.append(f"{old_topic}{message.ZIGBEE2MQTT_AVAILABILITY_SUFFIX}")

    with metrics.metrics_lock:
        for topic in old_topics:
            for series in metrics.topic_series.pop(topic, set()):
                metrics.remove_series(series)


def on_message(_, userdata, msg):
    """Expose metrics to prometheus when a message has been published (callback)."""

    if msg.topic.startswith("zigbee2mqtt/") and msg.topic.endswith("/rename"):
        _zigbee2mqtt_rename(msg)
        return

    for ignore in settings.IGNORED_TOPICS:
        if fnmatch.fnmatch(msg.topic, ignore):
            LOG.debug('Topic "%s" was ignored by entry "%s"', msg.topic, ignore)
            return

    if settings.LOG_MQTT_MESSAGE:
        LOG.debug("New message from MQTT: %s - %s", msg.topic, msg.payload)

    topic, payload = message.parse_message(msg.topic, msg.payload)

    if not topic or not payload:
        return

    if settings.MQTT_V5_PROTOCOL:
        additional_labels = message.parse_properties(msg.properties)
    else:
        additional_labels = {}

    if settings.PARSE_MSG_PAYLOAD:
        metrics.parse_metrics(
            payload, topic, msg.topic, userdata["client_id"], labels=additional_labels
        )

    # increment received message counter
    labels = {settings.TOPIC_LABEL: topic}
    if settings.MQTT_EXPOSE_CLIENT_ID:
        labels["client_id"] = userdata["client_id"]

    metrics.message_counter.labels(**labels).inc()


def run():
    """Start the exporter."""
    if settings.MQTT_V5_PROTOCOL:
        client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=settings.MQTT_CLIENT_ID,
            protocol=mqtt.MQTTv5,
        )
    else:
        # if MQTT version 5 is not requested, we let MQTT lib choose the protocol version
        client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2, client_id=settings.MQTT_CLIENT_ID
        )

    client.enable_logger(LOG)

    if settings.MQTT_ENABLE_TLS:
        LOG.debug("Enabling TLS on MQTT client")
        ssl_context = ssl.create_default_context()

        # custom CA support
        if settings.MQTT_TLS_CA_CERT:
            LOG.debug("loading custom CA certificate")
            ssl_context.load_verify_locations(cafile=settings.MQTT_TLS_CA_CERT)
        else:
            ssl_context.load_default_certs()

        # mTLS settings
        if settings.MQTT_TLS_CLIENT_CERT and settings.MQTT_TLS_CLIENT_KEY:
            LOG.debug("[mTLS] loading client certificate and key")
            ssl_context.load_cert_chain(
                certfile=settings.MQTT_TLS_CLIENT_CERT, keyfile=settings.MQTT_TLS_CLIENT_KEY
            )

        if settings.MQTT_TLS_NO_VERIFY:
            LOG.debug("Not verifying MQTT certificate authority is trusted")
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE

        client.tls_set_context(ssl_context)

    def stop_request(signum, frame):
        """Stop handler for SIGTERM and SIGINT.

        Keyword arguments:
        signum -- signal number
        frame -- None or a frame object. Represents execution frames
        """
        LOG.warning("Stopping MQTT exporter")
        LOG.debug("SIGNAL: %s, FRAME: %s", signum, frame)
        client.disconnect()
        sys.exit(0)

    metrics.create_msg_counter_metrics()
    signal.signal(signal.SIGTERM, stop_request)
    signal.signal(signal.SIGINT, stop_request)

    # start prometheus server
    start_http_server(
        settings.PROMETHEUS_PORT,
        settings.PROMETHEUS_ADDRESS,
        certfile=settings.PROMETHEUS_CERT,
        keyfile=settings.PROMETHEUS_CERT_KEY,
        client_cafile=settings.PROMETHEUS_CA,
        client_capath=settings.PROMETHEUS_CA_DIR,
    )

    metrics.start_metrics_ttl_sweep_thread()

    # define mqtt client
    client.on_connect = on_connect
    client.on_message = on_message

    # start the connection and the loop
    if settings.MQTT_USERNAME and settings.MQTT_PASSWORD:
        client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD)
    client.connect(settings.MQTT_ADDRESS, settings.MQTT_PORT, settings.MQTT_KEEPALIVE)
    client.loop_forever()


def main_mqtt_exporter():
    """Main function of mqtt exporter"""
    parser = argparse.ArgumentParser(
        prog="MQTT-exporter",
        description="Simple generic MQTT Prometheus exporter for IoT working out of the box.",
        epilog="https://github.com/kpetremann/mqtt-exporter",
    )
    parser.add_argument("--test", action="store_true")
    args = parser.parse_args()

    if args.test:
        topic = input("topic: ")
        payload = input("payload: ")
        print()

        # clear registry
        collectors = list(REGISTRY._collector_to_names.keys())
        for collector in collectors:
            REGISTRY.unregister(collector)

        print("## Debug ##\n")
        original_topic = topic
        topic, payload = message.parse_message(topic, payload)
        print(f"parsed to: {topic} {payload}")

        metrics.parse_metrics(payload, topic, original_topic, "", labels=None)
        print("\n## Result ##\n")
        print(str(generate_latest().decode("utf-8")))
    else:
        run()


if __name__ == "__main__":
    main_mqtt_exporter()
