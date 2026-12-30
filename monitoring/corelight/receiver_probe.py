#!/usr/bin/env python3
"""Read indexed receiver timestamps and optionally publish numeric Zabbix evidence."""

import argparse
from datetime import datetime, timezone
import json
import math
import os
import re
import signal
import ssl
import stat
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import (
    HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener,
)

DESTINATIONS = ("utmstack", "humio")
IDENT = re.compile(r"[A-Za-z0-9_:.@#-]{1,128}")
FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,63}")
# The first search of a large log index can take over 3 s. Both tries and the pause between them fit the limit.
REQUEST_TIMEOUT_S = 8
RETRY_PAUSE_S = 1
RECEIVER_LIMIT_S = 18


class ProbeError(Exception):
    pass


class ProbeTimeout(Exception):
    pass


def probe_timeout(*_):
    raise ProbeTimeout


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def private_file(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("private file required")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("configuration limit")
    return data


def origin(value):
    if not isinstance(value, str) or len(value) > 512 or not value.isascii():
        raise ProbeError("unsupported_configuration")
    try:
        url = urlsplit(value)
        if (url.scheme == "https" and url.hostname and url.username is None and not url.query
                and not url.fragment and url.port != 0 and not any(c.isspace() for c in value)
                and re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*/?", url.path)):
            return value.rstrip("/")
    except ValueError:
        pass
    raise ProbeError("unsupported_configuration")


def request_json(opener, method, url, headers, body=None, expect=dict):
    request = Request(url, data=json.dumps(body).encode() if body is not None else None,
                      headers={"Accept": "application/json", "Content-Type": "application/json", **headers},
                      method=method)
    try:
        with opener.open(request, timeout=REQUEST_TIMEOUT_S) as response:
            if method == "DELETE":
                return None
            payload = response.read(32769)
        if len(payload) <= 32768:
            value = json.loads(payload)
            if isinstance(value, expect):
                return value
    except HTTPError as error:
        status = error.code
        error.close()
        if status in (401, 403):
            raise ProbeError("authentication_failure") from None
        if status in (404, 405):
            raise ProbeError("unsupported_configuration") from None
    except (URLError, OSError, ValueError, RecursionError):
        pass
    raise ProbeError("api_failure")


def setting(config, key, pattern=IDENT):
    value = config.get(key)
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ProbeError("unsupported_configuration")
    return value


def logscale(config, request, base, token, now):
    view = setting(config, "repository")
    sensor_field, source_field = (setting(config, key) for key in ("sensor_field", "source_field"))
    event_field = setting(config, "event_field")
    if (sensor_field == source_field or event_field in (sensor_field, source_field, "@ingesttimestamp")
            or not all(re.fullmatch(r"[@#A-Za-z_][A-Za-z0-9_.]*", field)
                       for field in (sensor_field, source_field, event_field))):
        raise ProbeError("unsupported_configuration")
    sensor, source = (setting(config, key) for key in ("sensor", "source"))
    unit = config.get("event_unit")
    if unit not in ("ms", "s"):
        raise ProbeError("unsupported_configuration")
    selection = [sensor_field, source_field, event_field, "@ingesttimestamp"]
    lql = (
        f'{sensor_field}={json.dumps(sensor)} {source_field}={json.dumps(source)}'
        f' | selectFromMax("@ingesttimestamp", include={json.dumps(selection)})'
    )
    headers = {"Authorization": "Bearer " + token}
    url = f"{base}/api/v1/repositories/{view}/queryjobs"
    created = request("POST", url, headers, {
        "queryString": lql, "start": "24h", "end": "now", "isLive": False,
        "useIngestTime": True, "noResultUntilDone": True,
    })
    job = setting(created, "id", re.compile(r"[a-zA-Z0-9_-]{1,128}"))
    url += "/" + job
    try:
        for _ in range(5):
            result = request("GET", url, headers)
            if result.get("cancelled") or result.get("warnings"):
                raise ProbeError("api_failure")
            if result.get("done") is True:
                rows = one_row(result.get("events"))
                if not rows:
                    return None
                if rows.get(sensor_field) != sensor or rows.get(source_field) != source:
                    raise ProbeError("unsupported_configuration")
                return (epoch(rows.get(event_field), unit), epoch(rows.get("@ingesttimestamp"), "ms"))
            time.sleep(0.4)
        raise ProbeError("api_failure")
    finally:
        try:
            request("DELETE", url, headers)
        except ProbeError:
            pass


def utmstack(config, request, base, token, now):
    # For Corelight syslog, @timestamp is Forwarder receipt time. SQL only returns indexed rows.
    sensor = setting(config, "sensor")
    origin_field = setting(config, "sensor_field", FIELD)
    data_type = setting(config, "data_type")
    source, source_field = setting(config, "source"), setting(config, "source_field", FIELD)
    if source_field == origin_field:
        raise ProbeError("unsupported_configuration")
    ingestion = config.get("ingestion_field", "@timestamp")
    if ingestion != "@timestamp" and not (isinstance(ingestion, str) and FIELD.fullmatch(ingestion)):
        raise ProbeError("unsupported_configuration")
    if ingestion in ("deviceTime", origin_field, source_field):
        raise ProbeError("unsupported_configuration")
    # Inputs are restricted to identifiers and simple literals. No arbitrary SQL in config.
    received = "`@timestamp`" if ingestion == "@timestamp" else ingestion
    query = (
        f"SELECT toString({origin_field}) AS sensor_id, toString({source_field}) AS stream_id, "
        f"toString(deviceTime) AS event_time, toString({received}) AS receipt_time FROM logs "
        f"WHERE dataType = '{data_type}' AND toString({origin_field}) = '{sensor}' "
        f"AND toString({source_field}) = '{source}' AND `@timestamp` >= toDateTime({int(now - 86400)}, 'UTC') "
        f"ORDER BY {received} DESC LIMIT 1"
    )
    result = request("POST", f"{base}/api/v1/log-analyzer/search-sql?page=1&size=1",
                     {"Utm-Api-Key": token}, {"query": query})
    row = one_row(result.get("data"))
    if row is None:
        return None
    if row.get("sensor_id") != sensor or row.get("stream_id") != source:
        raise ProbeError("unsupported_configuration")
    return epoch(row.get("event_time"), "utc"), epoch(row.get("receipt_time"), "utc")


def one_row(rows):
    if not isinstance(rows, list) or len(rows) > 1 or rows and not isinstance(rows[0], dict):
        raise ProbeError("api_failure")
    return rows[0] if rows else None


def epoch(value, unit):
    try:
        if unit == "utc":
            if not isinstance(value, str) or len(value) > 40:
                raise ValueError
            date = datetime.fromisoformat(value.replace("Z", "+00:00"))
            value = (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp()
        else:
            if type(value) not in (str, int, float) or len(str(value)) > 32:
                raise ValueError
            value = float(value) / (1000 if unit == "ms" else 1)
        if math.isfinite(value) and value > 0:
            return value
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    raise ProbeError("unsupported_configuration")


def document_field(document, name):
    """Read a flat or nested indexed field without evaluating anything from configuration."""
    if name in document:
        return document[name]
    value = document
    for part in name.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def utmstack_v11(config, request, base, token, now):
    # UTMStack 11 has no Log Analyzer SQL API. Its Elasticsearch search returns indexed log documents,
    # where @timestamp is receipt and deviceTime is the source event time.
    sensor, sensor_field = setting(config, "sensor"), setting(config, "sensor_field", FIELD)
    data_type = setting(config, "data_type")
    source, source_field = setting(config, "source"), setting(config, "source_field", FIELD)
    if source_field == sensor_field or "dataType" in (sensor_field, source_field) or config.get(
            "ingestion_field", "@timestamp") != "@timestamp":
        raise ProbeError("unsupported_configuration")
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    filters = [
        {"field": "dataType", "operator": "IS", "value": data_type},
        {"field": sensor_field, "operator": "IS", "value": sensor},
        {"field": source_field, "operator": "IS", "value": source},
        {"field": "@timestamp", "operator": "IS_BETWEEN",
         "value": [time.strftime(stamp, time.gmtime(now - 86400)), time.strftime(stamp, time.gmtime(now))]},
    ]
    params = urlencode({"page": 1, "size": 1, "top": 1, "indexPattern": "v11-log-*", "sort": "@timestamp,desc"})
    row = one_row(request("POST", f"{base}/api/elasticsearch/search?{params}", {"Utm-Api-Key": token}, filters,
                          expect=list))
    if row is None:
        return None
    document = row.get("_source", row)
    if not isinstance(document, dict) or document_field(document, sensor_field) != sensor or document_field(
            document, source_field) != source or document.get("dataType") != data_type:
        raise ProbeError("unsupported_configuration")
    return epoch(document.get("deviceTime"), "utc"), epoch(document.get("@timestamp"), "utc")


ADAPTERS = {"humio": {"logscale": logscale}, "utmstack": {"utmstack-v12": utmstack, "utmstack-v11": utmstack_v11}}


def probe(name, config, now, request=None):
    try:
        if not isinstance(config, dict) or config.get("adapter") not in ADAPTERS[name]:
            raise ProbeError("unsupported_configuration")
        read = ADAPTERS[name][config["adapter"]]
        token = config.get("credential")
        if not token:
            raise ProbeError("missing_credentials")
        if not isinstance(token, str) or not 1 <= len(token) <= 4096 or not all(33 <= ord(c) <= 126 for c in token):
            raise ProbeError("unsupported_configuration")
        base = origin(config.get("origin"))
        if request is None:
            context = ssl.create_default_context(cafile=config.get("ca_file"))
            opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), NoRedirect())

            def request(method, url, headers, body=None, expect=dict):
                return request_json(opener, method, url, headers, body, expect)

        freshness = config.get("freshness_s", 900)
        latency_limit = config.get("latency_s", 120)
        if any(type(value) is not int or not 1 <= value <= 86400 for value in (freshness, latency_limit)):
            raise ProbeError("unsupported_configuration")
        try:
            result = read(config, request, base, token, now)
        except ProbeError as error:
            # One retry absorbs a transient receiver error without hiding a persistent one.
            if str(error) != "api_failure":
                raise
            time.sleep(RETRY_PAUSE_S)
            result = read(config, request, base, token, now)
        if result is None:
            return {"probe_state": "no_recent_events", "last_check": int(now)}
        event_at, received_at = result
        if received_at > now + 30 or event_at > received_at + 30:
            raise ProbeError("clock_mismatch")
        receipt_age = max(0, int(now - received_at))
        latency = max(0, int(received_at - event_at))
        state = ("no_recent_events" if receipt_age > freshness else
                 "delayed_ingestion" if latency > latency_limit else "fresh")
        return {"probe_state": state, "last_check": int(now), "last_received": int(received_at),
                "event_at": int(event_at), "receipt_age_s": receipt_age, "latency_s": latency}
    except ProbeError as error:
        return {"probe_state": str(error), "last_check": int(now)}
    except (OSError, ValueError, TypeError):
        return {"probe_state": "unsupported_configuration", "last_check": int(now)}


def publish(config, results):
    host, identity = config.get("host"), config.get("psk_identity")
    if not all(isinstance(value, str) and 1 <= len(value) <= 128 and value.isascii() and value.isprintable()
               for value in (host, identity)):
        raise ValueError("invalid sender identity")
    server = setting(config, "server")
    host = json.dumps(host)
    path = config.get("psk_file")
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("invalid PSK path")
    private_file(path, 512)
    port = config.get("port", 10051)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid server port")
    rows = "".join(f'{host} corelight.export.{key}[{name}] {value}\n'
                   for name, sample in results.items() for key, value in sample.items())
    return subprocess.run(
        ["/usr/bin/zabbix_sender", "-z", server, "-p", str(port), "--tls-connect", "psk",
         "--tls-psk-identity", identity, "--tls-psk-file", path, "-i", "-"],
        input=rows, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False,
    ).returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config")
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    signal.signal(signal.SIGALRM, probe_timeout)
    try:
        config = json.loads(private_file(args.config, 16384))
        receivers = config["receivers"]
        if not isinstance(receivers, dict) or set(receivers) - set(DESTINATIONS) or not receivers:
            raise ValueError("invalid receiver configuration")
    except (OSError, TypeError, ValueError, KeyError, RecursionError):
        parser.exit(2, "Receiver probe requires a private, valid configuration file.\n")
    results = {}
    for name, settings in receivers.items():
        now = time.time()
        signal.alarm(RECEIVER_LIMIT_S)
        try:
            results[name] = probe(name, settings, now)
        except ProbeTimeout:
            results[name] = {"probe_state": "api_failure", "last_check": int(now)}
        finally:
            signal.alarm(0)
    delivery = "disabled"
    if args.send:
        try:
            delivery = "sent" if publish(config["sender"], results) else "sender_failure"
        except (ProbeError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            delivery = "sender_failure"
    print(json.dumps({"receivers": results, "delivery": delivery}, separators=(",", ":")))
    return int(delivery == "sender_failure")


if __name__ == "__main__":
    raise SystemExit(main())
