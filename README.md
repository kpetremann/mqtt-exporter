![CI](https://github.com/kpetremann/mqtt-exporter/actions/workflows/ci.yml/badge.svg)
[![Codacy Badge](https://api.codacy.com/project/badge/Grade/b1ca990b576342a48d771d472e64bc24)](https://www.codacy.com/app/kpetremann/mqtt-exporter?utm_source=github.com&amp;utm_medium=referral&amp;utm_content=kpetremann/mqtt-exporter&amp;utm_campaign=Badge_Grade)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Build and publish docker images](https://github.com/kpetremann/mqtt-exporter/actions/workflows/docker-release.yml/badge.svg)](https://hub.docker.com/r/kpetrem/mqtt-exporter)
[![Sponsor](https://img.shields.io/static/v1?label=Sponsor&message=%E2%9D%A4&logo=GitHub&color=%23fe8e86)](https://github.com/sponsors/kpetremann)

# MQTT-exporter

A generic Prometheus exporter for MQTT. It subscribes to your broker and turns every numeric value it receives into a Prometheus gauge, with no per-device configuration.

For example, this MQTT message:

```
topic:   zigbee2mqtt/0x00157d00032b1234
payload: {"temperature":26.24,"humidity":45.37}
```

becomes these metrics:

```
mqtt_temperature{topic="zigbee2mqtt_0x00157d00032b1234"} 26.24
mqtt_humidity{topic="zigbee2mqtt_0x00157d00032b1234"} 45.37
```

It works out of the box with Zigbee2MQTT, Shelly, ESPHome, Z-Wave JS UI, Hubitat, Meshtastic, and any device that publishes JSON or single values.

> [!IMPORTANT]
> The exporter creates at most 2000 metrics by default. To change this limit, set [`MAX_METRICS`](#metrics).

## Contents

- [Quick start](#quick-start)
- [Install](#install)
- [How messages become metrics](#how-messages-become-metrics)
- [Supported integrations](#supported-integrations)
- [Configuration](#configuration)
- [Recipes](#recipes)
- [Preview a conversion](#preview-a-conversion)
- [Contribute](#contribute)

## Quick start

1. Start the exporter. Replace `192.168.0.1` with the address of your MQTT broker:

   ```shell
   docker run -d -p 9000:9000 --restart unless-stopped --name mqtt-exporter \
     -e "MQTT_ADDRESS=192.168.0.1" kpetrem/mqtt-exporter
   ```

2. Check that metrics are exposed:

   ```shell
   curl http://localhost:9000/metrics
   ```

   You should see `mqtt_message_total` lines for each topic that received a message.

3. Add the exporter to your Prometheus configuration:

   ```yaml
   scrape_configs:
     - job_name: mqtt-exporter
       static_configs:
         - targets: ["mqtt-exporter:9000"]
   ```

## Install

### Docker

```shell
docker run -d -p 9000:9000 --restart unless-stopped --name mqtt-exporter \
  -e "MQTT_ADDRESS=192.168.0.1" kpetrem/mqtt-exporter
```

### Docker Compose

```yaml
services:
  mqtt-exporter:
    image: kpetrem/mqtt-exporter
    ports:
      - 9000:9000
    environment:
      - MQTT_ADDRESS=192.168.0.1
    restart: unless-stopped
```

For a complete monitoring stack with Mosquitto, Zigbee2MQTT, Prometheus, Alertmanager, and Grafana, see the [full stack example](doc/example/docker-compose.yml).

### Helm

```shell
helm repo add mqtt-exporter https://kpetremann.github.io/mqtt-exporter
helm install mqtt-exporter mqtt-exporter/mqtt-exporter \
  --set mqttExporter.mqtt.connection.address=192.168.0.1
```

See [`values.yaml`](charts/mqtt-exporter/values.yaml) for all chart options.

### Python

Requires Python 3.10 or later.

```shell
pip install mqtt-exporter
MQTT_ADDRESS=192.168.0.1 mqtt-exporter
```

## How messages become metrics

### Metric and label names

Each numeric field in the payload becomes a gauge named `<PROMETHEUS_PREFIX><field>`. The MQTT topic becomes the `topic` label, with `/` replaced by `_`.

To change the prefix or the label name, set `PROMETHEUS_PREFIX` and `TOPIC_LABEL`. See [Configuration](#configuration).

### JSON payloads

The exporter reads every numeric value in a JSON object. Nested objects and lists are flattened, and their keys are joined with `_`:

```
topic:   zigbee2mqtt/kitchen
payload: {"state":"ON","color":{"x":0.3,"y":0.5}}
```

```
mqtt_state{topic="zigbee2mqtt_kitchen"} 1.0
mqtt_color_x{topic="zigbee2mqtt_kitchen"} 0.3
mqtt_color_y{topic="zigbee2mqtt_kitchen"} 0.5
```

Values that are not numbers and not a known state are ignored.

### Single-value payloads

When the payload is a single value, the last topic element is the metric name. The first two topic elements form the `topic` label:

```
topic:   shellies/bedroom/sensor/temperature
payload: 20.00
```

```
mqtt_temperature{topic="shellies_bedroom"} 20.0
```

Some devices, such as the Shelly 3EM, need more of the topic to tell sensors apart. To keep every element except the last, set `KEEP_FULL_TOPIC=true`.

### State values

The exporter converts these strings to numbers, case-insensitively:

| Value | Converted to |
| --- | --- |
| `ON`, `TRUE`, `ONLINE` | `1` |
| `OFF`, `FALSE`, `OFFLINE` | `0` |

To add your own mappings, set `STATE_VALUES`, for example `STATE_VALUES="OPEN=1,CLOSED=0"`.

### Additional metrics

| Metric | When | Description |
| --- | --- | --- |
| `mqtt_message_total` | Always | Counter of messages received per topic. |
| `<metric>_ts` | `EXPOSE_LAST_SEEN=true` | Unix timestamp of the last update of `<metric>`. |

### MQTT v5 user properties

With `MQTT_V5_PROTOCOL=true`, the user properties of each message are added as labels on its metrics.

### Stale metrics

By default, a gauge keeps its last value forever, even when the device stops publishing. To remove gauges that have not been updated for a while, set `MQTT_METRICS_EXPIRE_SECONDS`. Prometheus then sees missing data instead of a frozen value.

Set the expiry to several times your Prometheus `scrape_interval`, so a slow device does not make the series flap. Expiry does not apply to `mqtt_message_total`.

## Supported integrations

| Integration | Enabled by default | Setting |
| --- | --- | --- |
| Zigbee2MQTT | Yes | `ZIGBEE2MQTT_AVAILABILITY` for availability metrics |
| Shelly | Yes | `KEEP_FULL_TOPIC` for the Shelly 3EM |
| Z-Wave JS UI (Zwavejs2Mqtt) | Yes, topics starting with `zwave/` | `ZWAVE_TOPIC_PREFIX` |
| Hubitat | Yes, topics starting with `hubitat/` | `HUBITAT_TOPIC_PREFIXES` |
| Meshtastic | Yes, topics starting with `msh/` | `MESHTASTIC_TOPIC_PREFIX` |
| ESPHome | No | `ESPHOME_TOPIC_PREFIXES` |

Tested devices:

- Aqara/Xiaomi sensors (WSDCGQ11LM, VOCKQJK11LM)
- SONOFF sensors (SNZB-02)
- Shelly H&T Wi-Fi
- Shelly 3EM, with `KEEP_FULL_TOPIC=true`

Users also run the exporter with [AI-on-the-edge-device](https://github.com/jomjol/AI-on-the-edge-device) and [deye-inverter-mqtt](https://github.com/kbialek/deye-inverter-mqtt).

### Zigbee2MQTT

When a device is renamed in Zigbee2MQTT, the exporter removes the metrics of the old name.

Zigbee2MQTT publishes device availability on a separate `<device>/availability` topic. This gives two `topic` labels for the same device:

```
mqtt_state{topic="zigbee2mqtt_garage_availability"} 1.0
mqtt_temperature{topic="zigbee2mqtt_garage"} 22.1
```

To merge them, set `ZIGBEE2MQTT_AVAILABILITY=true`. The exporter removes the suffix and renames the metric to `mqtt_zigbee_availability`, because `mqtt_state` is too common a name:

```
mqtt_zigbee_availability{topic="zigbee2mqtt_garage"} 1.0
mqtt_temperature{topic="zigbee2mqtt_garage"} 22.1
```

> [!WARNING]
> The legacy availability payload is not supported. Zigbee2MQTT v2 removed it. On older versions, disable [`advanced.legacy_availability_payload`](https://github.com/Koenkk/zigbee2mqtt.io/blob/6d62760660b7a98b95539af82d46ac6bf03d688a/docs/guide/configuration/device-availability.md).

### Z-Wave JS UI

Use [named topics](https://zwave-js.github.io/zwavejs2mqtt/#/usage/setup?id=gateway). Topics must contain an `endpoint_<n>` element. If you changed the topic prefix in Z-Wave JS UI, set the same value in `ZWAVE_TOPIC_PREFIX`.

### ESPHome

Only the default [`state_topic`](https://esphome.io/components/mqtt.html#mqtt-component-base-configuration) is supported: `<prefix>/<component_type>/<component_name>/state`.

To enable ESPHome, list your topic prefixes in `ESPHOME_TOPIC_PREFIXES`, separated by commas:

```shell
ESPHOME_TOPIC_PREFIXES="esphome-weather-indoor,esphome-weather-outdoor"
```

Prefixes match the start of the topic. In this example, `ESPHOME_TOPIC_PREFIXES="esphome"` matches both devices.

### Hubitat

Topics have the form `hubitat/<hub>/<device>/attributes/<attribute>/value`. To match other prefixes, set `HUBITAT_TOPIC_PREFIXES` to a comma-separated list.

### Meshtastic

Topics have the form `msh/<region>/2/json/<channel>/<user-id>`. Only the [JSON format](https://meshtastic.org/docs/software/integrations/mqtt/#mqtt-topics) is supported, not protobuf.

## Configuration

All settings are environment variables. Boolean settings accept `true` or `false`, case-insensitively.

### MQTT connection

| Variable | Default | Description |
| --- | --- | --- |
| `MQTT_ADDRESS` | `127.0.0.1` | Broker IP address or hostname. |
| `MQTT_PORT` | `1883` | Broker TCP port. |
| `MQTT_TOPIC` | `#` | Comma-separated list of topics to subscribe to. |
| `MQTT_IGNORED_TOPICS` | | Comma-separated list of topics to ignore. Accepts `*` and `?` wildcards. |
| `MQTT_KEEPALIVE` | `60` | Keepalive interval in seconds. |
| `MQTT_USERNAME` | | Username for broker authentication. |
| `MQTT_PASSWORD` | | Password for broker authentication. Cannot be used with `MQTT_PASSWORD_FILE`. |
| `MQTT_PASSWORD_FILE` | | File containing the password. Cannot be used with `MQTT_PASSWORD`. |
| `MQTT_V5_PROTOCOL` | `false` | Use MQTT v5 instead of letting the client choose. |
| `MQTT_CLIENT_ID` | | Client ID for the MQTT connection. |
| `MQTT_EXPOSE_CLIENT_ID` | `false` | Add a `client_id` label to all metrics. |

### MQTT TLS

| Variable | Default | Description |
| --- | --- | --- |
| `MQTT_ENABLE_TLS` | `false` | Connect to the broker with TLS. |
| `MQTT_TLS_NO_VERIFY` | `false` | Skip certificate verification. |
| `MQTT_TLS_CA_CERT` | System CAs | Path to a custom CA certificate. |
| `MQTT_TLS_CLIENT_CERT` | | Path to the client certificate, for mTLS. |
| `MQTT_TLS_CLIENT_KEY` | | Path to the client private key, for mTLS. |

### Prometheus endpoint

| Variable | Default | Description |
| --- | --- | --- |
| `PROMETHEUS_ADDRESS` | `0.0.0.0` | Address the HTTP server listens on. |
| `PROMETHEUS_PORT` | `9000` | Port the HTTP server listens on. |
| `PROMETHEUS_CERT` | | Certificate for HTTPS. Requires `PROMETHEUS_CERT_KEY`. |
| `PROMETHEUS_CERT_KEY` | | Private key for HTTPS. Requires `PROMETHEUS_CERT`. |
| `PROMETHEUS_CA` | | CA file to verify client certificates. |
| `PROMETHEUS_CA_DIR` | | Directory of CA certificates to verify client certificates. |

The endpoint uses plain HTTP unless both `PROMETHEUS_CERT` and `PROMETHEUS_CERT_KEY` are set.

### Metrics

| Variable | Default | Description |
| --- | --- | --- |
| `PROMETHEUS_PREFIX` | `mqtt_` | Prefix added to every metric name. |
| `TOPIC_LABEL` | `topic` | Name of the label that holds the topic. |
| `MAX_METRICS` | `2000` | Maximum number of metrics. New metrics are dropped once the limit is reached. `0` means no limit. |
| `PARSE_MSG_PAYLOAD` | `true` | Create metrics from payloads. When `false`, only `mqtt_message_total` is exposed. |
| `KEEP_FULL_TOPIC` | `false` | For single-value payloads, keep the whole topic instead of the first two elements. |
| `STATE_VALUES` | | Extra string-to-number mappings, for example `OPEN=1,CLOSED=0`. Added to the [default mappings](#state-values). |
| `EXPOSE_LAST_SEEN` | `false` | Add a `<metric>_ts` gauge with the last update timestamp. |
| `MQTT_METRICS_EXPIRE_SECONDS` | Disabled | Remove payload gauges not updated for this many seconds. `0` or empty disables expiry. |
| `MQTT_METRICS_EXPIRE_INTERVAL_SECONDS` | Half the expiry, at most `30` | Seconds between expiry checks. |

### Integrations

| Variable | Default | Description |
| --- | --- | --- |
| `ZIGBEE2MQTT_AVAILABILITY` | `false` | Merge Zigbee2MQTT availability into the device topic. |
| `ZWAVE_TOPIC_PREFIX` | `zwave/` | Topic prefix of Z-Wave JS UI messages. |
| `ESPHOME_TOPIC_PREFIXES` | | Comma-separated topic prefixes of ESPHome messages. Empty disables ESPHome. |
| `HUBITAT_TOPIC_PREFIXES` | `hubitat/` | Comma-separated topic prefixes of Hubitat messages. |
| `MESHTASTIC_TOPIC_PREFIX` | `msh/` | Topic prefix of Meshtastic messages. |

### Logging

| Variable | Default | Description |
| --- | --- | --- |
| `LOG_LEVEL` | `INFO` | Log level: `DEBUG`, `INFO`, `WARNING`, or `ERROR`. |
| `LOG_MQTT_MESSAGE` | `false` | Log every received MQTT message. Requires `LOG_LEVEL=DEBUG`. |

## Recipes

### Use shorter metric and label names

By default, a Zigbee2MQTT sensor gives `mqtt_temperature{topic="zigbee2mqtt_bedroom"}`. To get `sensor_temperature{sensor="bedroom"}`:

1. Change the prefix and label name:

   ```yaml
   services:
     mqtt-exporter:
       image: kpetrem/mqtt-exporter
       ports:
         - 9000:9000
       environment:
         - MQTT_ADDRESS=192.168.0.1
         - PROMETHEUS_PREFIX=sensor_
         - TOPIC_LABEL=sensor
       restart: unless-stopped
   ```

2. Remove the `zigbee2mqtt_` prefix from the label in Prometheus:

   ```yaml
   scrape_configs:
     - job_name: mqtt-exporter
       static_configs:
         - targets: ["mqtt-exporter:9000"]
       metric_relabel_configs:
         - source_labels: [sensor]
           regex: "zigbee2mqtt_(.*)"
           replacement: "$1"
           target_label: sensor
   ```

Result:

```
sensor_temperature{sensor="bedroom"} 22.3
```

### Keep metrics long term

Prometheus is not designed for long-term storage. To keep months or years of sensor data, send it to a long-term store such as [VictoriaMetrics](https://victoriametrics.com/).

## Preview a conversion

To see which metrics a message produces without connecting to a broker, run the exporter in test mode and enter a topic and a payload:

```
$ mqtt-exporter --test
topic: zigbee2mqtt/0x00157d00032b1234
payload: {"temperature":26.24,"humidity":45.37}

## Debug ##

parsed to: zigbee2mqtt_0x00157d00032b1234 {'temperature': 26.24, 'humidity': 45.37}
INFO:mqtt-exporter:creating prometheus metric: PromMetricId(name='mqtt_temperature', labels=())
INFO:mqtt-exporter:creating prometheus metric: PromMetricId(name='mqtt_humidity', labels=())

## Result ##

# HELP mqtt_temperature metric generated from MQTT message.
# TYPE mqtt_temperature gauge
mqtt_temperature{topic="zigbee2mqtt_0x00157d00032b1234"} 26.24
# HELP mqtt_humidity metric generated from MQTT message.
# TYPE mqtt_humidity gauge
mqtt_humidity{topic="zigbee2mqtt_0x00157d00032b1234"} 45.37
```

From a clone of the repository, run `python exporter.py --test` instead.

## Contribute

See the [developer guide](CONTRIBUTING.md).

## Support

If this project is useful to you, you can [sponsor me on GitHub](https://github.com/sponsors/kpetremann) or buy me a coffee:

<a href="https://www.buymeacoffee.com/kpetremann" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;" ></a>
