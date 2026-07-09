import argparse
import json
import os
import sys
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from pubsub import pub

import meshtastic.serial_interface
from serial.tools import list_ports
from meshtastic.protobuf import portnums_pb2
from meshtastic.protobuf import telemetry_pb2

try:
    from meshtastic.protobuf import mesh_pb2
except Exception:
    mesh_pb2 = None


INTERESTING_PORTS = {
    "TELEMETRY_APP",
    "NEIGHBORINFO_APP",
    "TRACEROUTE_APP",
    "NODEINFO_APP",
    "POSITION_APP",
    "TEXT_MESSAGE_APP",
    "ROUTING_APP",
}

PORT_HINTS = (
    "meshtastic",
    "nrf",
    "239a",
    "2e8a",
    "10c4",
    "1a86",
    "cp210",
    "ch340",
    "ch910",
    "usb serial",
    "szeregowe usb",
    "uart",
    "adafruit",
    "rak",
    "heltec",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def available_serial_ports() -> list[Any]:
    return list(list_ports.comports())


def format_serial_ports(ports: list[Any]) -> str:
    if not ports:
        return "No serial ports detected"
    return "\n".join(
        f"  {port.device}: {port.description} [{port.hwid}]" for port in ports
    )


def detect_serial_port() -> str:
    ports = available_serial_ports()
    if not ports:
        raise RuntimeError("No serial ports detected")
    if len(ports) == 1:
        return str(ports[0].device)

    matches = []
    for port in ports:
        text = f"{port.device} {port.description} {port.hwid}".lower()
        if any(hint.lower() in text for hint in PORT_HINTS):
            matches.append(port)
    if len(matches) == 1:
        return str(matches[0].device)

    details = format_serial_ports(ports)
    if matches:
        matched = ", ".join(str(port.device) for port in matches)
        raise RuntimeError(
            f"Multiple likely Meshtastic serial ports detected ({matched}). "
            f"Pass --port explicitly.\n{details}"
        )
    raise RuntimeError(
        "Could not auto-detect Meshtastic serial port. Pass --port explicitly.\n"
        + details
    )


def resolve_serial_port(port: Optional[str]) -> str:
    if port:
        return port
    detected = detect_serial_port()
    print(f"Auto-detected Meshtastic serial port: {detected}", flush=True)
    return detected


def node_id_str(num: Any) -> str:
    if num is None:
        return "?"
    if isinstance(num, str):
        value = num.strip()
        if value.startswith("!"):
            return value.lower()
        try:
            return f"!{int(value, 16):08x}"
        except ValueError:
            return value
    return f"!{int(num):08x}"


def parse_node_id(value: str) -> int:
    value = value.strip().lower()
    if value.startswith("!"):
        value = value[1:]
    if value.startswith("0x"):
        value = value[2:]
    return int(value, 16)


def fmt_num(value: Any, suffix: str = "") -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.2f}{suffix}"
    return f"{value}{suffix}"


def get_nested(data: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in data:
            return data[name]
    return None


def safe_data(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(k): safe_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [safe_data(v) for v in value]
    return str(value)


def decode_text_payload(decoded: dict[str, Any]) -> Optional[str]:
    text = decoded.get("text")
    if text is not None:
        return str(text)

    payload = decoded.get("payload")
    if isinstance(payload, bytes):
        try:
            return payload.decode("utf-8", errors="replace")
        except Exception:
            return payload.hex()
    if isinstance(payload, str):
        try:
            raw = bytes.fromhex(payload)
            return raw.decode("utf-8", errors="replace")
        except ValueError:
            return payload
    return None


def make_traceroute_payload() -> bytes:
    if mesh_pb2 and hasattr(mesh_pb2, "RouteDiscovery"):
        return mesh_pb2.RouteDiscovery().SerializeToString()
    return b""


def packet_summary(packet: dict[str, Any]) -> dict[str, Any]:
    decoded = packet.get("decoded") or {}
    portnum = decoded.get("portnum") or "UNKNOWN"
    from_num = packet.get("from")
    to_num = packet.get("to")
    summary = {
        "ts": utc_now_iso(),
        "type": str(portnum),
        "from": packet.get("fromId") or node_id_str(from_num),
        "to": packet.get("toId") or node_id_str(to_num),
        "packet_id": packet.get("id"),
        "rx_snr": packet.get("rxSnr"),
        "rx_rssi": packet.get("rxRssi"),
        "channel": packet.get("channel"),
        "hop_limit": packet.get("hopLimit"),
        "hop_start": packet.get("hopStart"),
        "relay_node": packet.get("relayNode"),
        "decoded": safe_data(decoded),
    }

    if portnum == "TEXT_MESSAGE_APP":
        summary["text_message"] = {
            "text": decode_text_payload(decoded),
            "emoji": decoded.get("emoji"),
            "reply_id": get_nested(decoded, "replyId", "reply_id"),
        }

    telemetry = decoded.get("telemetry") or {}
    device = telemetry.get("deviceMetrics") or telemetry.get("device_metrics") or {}
    if device:
        summary["device"] = {
            "battery": get_nested(device, "batteryLevel", "battery_level"),
            "voltage": device.get("voltage"),
            "uptime_seconds": get_nested(device, "uptimeSeconds", "uptime_seconds"),
            "channel_utilization": get_nested(
                device, "channelUtilization", "channel_utilization"
            ),
            "air_util_tx": get_nested(device, "airUtilTx", "air_util_tx"),
        }

    environment = (
        telemetry.get("environmentMetrics")
        or telemetry.get("environment_metrics")
        or {}
    )
    if environment:
        summary["environment"] = {
            "temperature": environment.get("temperature"),
            "relative_humidity": get_nested(
                environment, "relativeHumidity", "relative_humidity"
            ),
            "barometric_pressure": get_nested(
                environment, "barometricPressure", "barometric_pressure"
            ),
            "voltage": environment.get("voltage"),
            "current": environment.get("current"),
        }

    power = telemetry.get("powerMetrics") or telemetry.get("power_metrics") or {}
    if power:
        summary["power"] = {
            key: value
            for key, value in {
                "ch1_voltage": get_nested(power, "ch1Voltage", "ch1_voltage"),
                "ch1_current": get_nested(power, "ch1Current", "ch1_current"),
                "ch2_voltage": get_nested(power, "ch2Voltage", "ch2_voltage"),
                "ch2_current": get_nested(power, "ch2Current", "ch2_current"),
                "ch3_voltage": get_nested(power, "ch3Voltage", "ch3_voltage"),
                "ch3_current": get_nested(power, "ch3Current", "ch3_current"),
            }.items()
            if value is not None
        }

    local_stats = telemetry.get("localStats") or telemetry.get("local_stats") or {}
    if local_stats:
        summary["local_stats"] = {
            key: value
            for key, value in {
                "uptime_seconds": get_nested(local_stats, "uptimeSeconds", "uptime_seconds"),
                "channel_utilization": get_nested(
                    local_stats, "channelUtilization", "channel_utilization"
                ),
                "air_util_tx": get_nested(local_stats, "airUtilTx", "air_util_tx"),
                "packets_tx": get_nested(local_stats, "numPacketsTx", "num_packets_tx"),
                "packets_rx": get_nested(local_stats, "numPacketsRx", "num_packets_rx"),
                "packets_rx_bad": get_nested(
                    local_stats, "numPacketsRxBad", "num_packets_rx_bad"
                ),
                "online_nodes": get_nested(local_stats, "numOnlineNodes", "num_online_nodes"),
                "total_nodes": get_nested(local_stats, "numTotalNodes", "num_total_nodes"),
                "rx_dupe": get_nested(local_stats, "numRxDupe", "num_rx_dupe"),
                "tx_relay": get_nested(local_stats, "numTxRelay", "num_tx_relay"),
                "tx_relay_canceled": get_nested(
                    local_stats, "numTxRelayCanceled", "num_tx_relay_canceled"
                ),
                "heap_total_bytes": get_nested(
                    local_stats, "heapTotalBytes", "heap_total_bytes"
                ),
                "heap_free_bytes": get_nested(local_stats, "heapFreeBytes", "heap_free_bytes"),
                "noise_floor": get_nested(local_stats, "noiseFloor", "noise_floor"),
            }.items()
            if value is not None
        }

    position = decoded.get("position") or {}
    if position:
        summary["position"] = {
            "latitude": position.get("latitude"),
            "longitude": position.get("longitude"),
            "altitude": position.get("altitude"),
            "time": position.get("time"),
            "timestamp": position.get("timestamp"),
            "location_source": get_nested(position, "locationSource", "location_source"),
            "precision_bits": get_nested(position, "precisionBits", "precision_bits"),
            "pdop": position.get("PDOP") or position.get("pdop"),
            "ground_speed": get_nested(position, "groundSpeed", "ground_speed"),
            "ground_track": get_nested(position, "groundTrack", "ground_track"),
            "sats_in_view": get_nested(position, "satsInView", "sats_in_view"),
        }

    user = decoded.get("user") or {}
    if user:
        summary["nodeinfo"] = {
            "id": user.get("id"),
            "long_name": get_nested(user, "longName", "long_name"),
            "short_name": get_nested(user, "shortName", "short_name"),
            "hw_model": get_nested(user, "hwModel", "hw_model"),
            "role": user.get("role"),
            "is_unmessagable": get_nested(user, "isUnmessagable", "is_unmessagable"),
            "macaddr": user.get("macaddr"),
        }

    neighborinfo = decoded.get("neighborinfo") or {}
    if neighborinfo:
        neighbors = neighborinfo.get("neighbors") or []
        summary["neighborinfo"] = {
            "node_id": node_id_str(neighborinfo.get("nodeId")),
            "last_sent_by_id": node_id_str(neighborinfo.get("lastSentById")),
            "interval_sec": neighborinfo.get("nodeBroadcastIntervalSecs"),
            "neighbors": [
                {
                    "node_id": node_id_str(n.get("nodeId")),
                    "snr": n.get("snr"),
                }
                for n in neighbors
            ],
        }

    routing = decoded.get("routing") or {}
    if routing:
        summary["routing"] = {
            "error_reason": get_nested(routing, "errorReason", "error_reason"),
            "route": [node_id_str(n) for n in routing.get("route", [])],
            "request_id": get_nested(decoded, "requestId", "request_id"),
        }

    traceroute = decoded.get("traceroute") or decoded.get("route") or {}
    if isinstance(traceroute, dict) and traceroute:
        route = (
            traceroute.get("route")
            or traceroute.get("nodes")
            or traceroute.get("nodeIds")
            or traceroute.get("node_ids")
            or []
        )
        back_route = (
            traceroute.get("backRoute")
            or traceroute.get("back_route")
            or traceroute.get("routeBack")
            or traceroute.get("route_back")
            or traceroute.get("returnRoute")
            or traceroute.get("return_route")
            or []
        )
        snr_towards = (
            traceroute.get("snrTowards")
            or traceroute.get("snr_towards")
            or traceroute.get("snr")
            or []
        )
        snr_back = traceroute.get("snrBack") or traceroute.get("snr_back") or []
        summary["traceroute"] = {
            "route": [node_id_str(n) for n in route],
            "back_route": [node_id_str(n) for n in back_route],
            "snr_towards": [round(float(v) / 4, 2) for v in snr_towards],
            "snr_back": [round(float(v) / 4, 2) for v in snr_back],
        }

    return summary


class PacketLogger:
    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.file = open(path, "a", encoding="utf-8")

    def write(self, entry: dict[str, Any]) -> None:
        with self.lock:
            self.file.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self.file.flush()

    def close(self) -> None:
        with self.lock:
            self.file.close()


class NetworkStore:
    def __init__(self, path: str, packet_log_path: str) -> None:
        self.path = path
        self.packet_log_path = packet_log_path
        self.lock = threading.Lock()
        self.nodes: dict[str, dict[str, Any]] = {}
        self.links: dict[str, dict[str, Any]] = {}
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        if not self._load():
            self._load_packet_log()
            self._save_locked()

    def update(self, entry: dict[str, Any]) -> None:
        with self.lock:
            self._apply_entry_locked(entry)
            self._save_locked()

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            nodes = sorted(
                self.nodes.values(),
                key=lambda n: (n.get("last_seen") or "", n.get("id") or ""),
                reverse=True,
            )
            links = sorted(
                self.links.values(),
                key=lambda l: (l.get("last_seen") or "", l.get("from") or "", l.get("to") or ""),
                reverse=True,
            )
            return {
                "nodes": [dict(node) for node in nodes],
                "links": [dict(link) for link in links],
                "updated_at": max(
                    [node.get("last_seen") or "" for node in nodes]
                    + [link.get("last_seen") or "" for link in links]
                    + [""]
                ),
            }

    def _load(self) -> bool:
        if not os.path.exists(self.path):
            return False
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.nodes = {
                str(node["id"]): dict(node)
                for node in data.get("nodes", [])
                if isinstance(node, dict) and node.get("id")
            }
            self.links = {
                self._link_key(str(link.get("from")), str(link.get("to"))): dict(link)
                for link in data.get("links", [])
                if isinstance(link, dict) and link.get("from") and link.get("to")
            }
            return True
        except (OSError, json.JSONDecodeError, TypeError, KeyError):
            self.nodes = {}
            self.links = {}
            return False

    def _load_packet_log(self) -> None:
        if not os.path.exists(self.packet_log_path):
            return
        try:
            with open(self.packet_log_path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        self._apply_entry_locked(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except OSError:
            return

    def _apply_entry_locked(self, entry: dict[str, Any]) -> None:
        if entry.get("direction") == "tx":
            return
        ts = entry.get("ts") or utc_now_iso()
        source = entry.get("from")
        if source and source not in ("?", "^all", "!ffffffff"):
            node = self._node_locked(source, ts)
            node["last_seen"] = ts
            node["packet_count"] = int(node.get("packet_count") or 0) + 1
            node["last_type"] = entry.get("type")
            node["rx_snr"] = entry.get("rx_snr")
            node["rx_rssi"] = entry.get("rx_rssi")
            for key in ("device", "environment", "power", "local_stats", "position"):
                if entry.get(key):
                    node[key] = entry[key]
            nodeinfo = entry.get("nodeinfo") or {}
            if nodeinfo:
                node["short_name"] = nodeinfo.get("short_name")
                node["long_name"] = nodeinfo.get("long_name")
                node["hw_model"] = nodeinfo.get("hw_model")

        neighborinfo = entry.get("neighborinfo") or {}
        if neighborinfo:
            node_id = neighborinfo.get("node_id") or source
            if node_id:
                self._node_locked(node_id, ts)["last_seen"] = ts
                for neighbor in neighborinfo.get("neighbors") or []:
                    target = neighbor.get("node_id")
                    if target:
                        self._node_locked(target, ts)
                        self._link_locked(
                            node_id,
                            target,
                            neighbor.get("snr"),
                            ts,
                            "neighborinfo",
                        )

        traceroute = entry.get("traceroute") or {}
        if traceroute:
            responder = entry.get("from")
            requester = entry.get("to")
            self._apply_route_locked(
                self._route_between_endpoints(
                    traceroute.get("route") or [],
                    requester,
                    responder,
                ),
                traceroute.get("snr_towards") or [],
                ts,
                "traceroute",
            )
            self._apply_route_locked(
                self._route_between_endpoints(
                    traceroute.get("back_route") or [],
                    responder,
                    requester,
                ),
                traceroute.get("snr_back") or [],
                ts,
                "traceroute",
            )

    def _route_between_endpoints(
        self, route: list[str], start: Any, end: Any
    ) -> list[str]:
        clean_route = [
            node for node in route if node and node not in ("?", "^all", "!ffffffff")
        ]
        if start and start not in ("?", "^all", "!ffffffff") and start not in clean_route:
            clean_route = [start] + clean_route
        if end and end not in ("?", "^all", "!ffffffff") and end not in clean_route:
            clean_route = clean_route + [end]
        return clean_route

    def _apply_route_locked(
        self, route: list[str], snrs: list[Any], ts: str, source: str
    ) -> None:
        clean_route = [node for node in route if node and node not in ("?", "^all", "!ffffffff")]
        if len(clean_route) < 2:
            return
        for node_id in clean_route:
            self._node_locked(node_id, ts)
        for index, from_id in enumerate(clean_route[:-1]):
            snr_index = index + 1 if len(snrs) > len(clean_route) else index
            snr = snrs[snr_index] if snr_index < len(snrs) else None
            self._link_locked(from_id, clean_route[index + 1], snr, ts, source)

    def _node_locked(self, node_id: str, ts: str) -> dict[str, Any]:
        node = self.nodes.get(node_id)
        if not node:
            node = {"id": node_id, "first_seen": ts, "last_seen": ts, "packet_count": 0}
            self.nodes[node_id] = node
        return node

    def _link_locked(
        self, from_id: str, to_id: str, snr: Any, ts: str, source: str
    ) -> None:
        key = self._link_key(from_id, to_id)
        link = self.links.get(key)
        if not link:
            link = {"from": from_id, "to": to_id, "first_seen": ts, "samples": 0}
            self.links[key] = link
        link["last_seen"] = ts
        link["source"] = source
        link["snr"] = snr
        link["samples"] = int(link.get("samples") or 0) + 1

    def _save_locked(self) -> None:
        payload = {
            "updated_at": utc_now_iso(),
            "nodes": sorted(self.nodes.values(), key=lambda n: n.get("id") or ""),
            "links": sorted(
                self.links.values(),
                key=lambda l: (l.get("from") or "", l.get("to") or ""),
            ),
        }
        tmp_path = self.path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self.path)
        except OSError:
            return

    @staticmethod
    def _link_key(from_id: str, to_id: str) -> str:
        return f"{from_id}>{to_id}"


@dataclass
class AppState:
    started_at: float = field(default_factory=time.time)
    total_packets: int = 0
    logged_packets: int = 0
    by_port: Counter = field(default_factory=Counter)
    by_node: Counter = field(default_factory=Counter)
    recent: deque = field(default_factory=lambda: deque(maxlen=40))
    text_messages: deque = field(default_factory=lambda: deque(maxlen=40))
    responses: deque = field(default_factory=lambda: deque(maxlen=5))
    sent_requests: deque = field(default_factory=lambda: deque(maxlen=10))
    text_channel: int = 0
    last_packet: Optional[dict[str, Any]] = None
    last_response: Optional[dict[str, Any]] = None
    last_error: str = ""
    last_action: str = ""
    pending: Optional[dict[str, Any]] = None
    cooldown_until: float = 0.0
    command_buffer: str = ""
    running: bool = True
    lock: threading.Lock = field(default_factory=threading.Lock)


class MeshDiagApp:
    def __init__(
        self,
        port: str,
        log_path: str,
        log_all: bool,
        network_log_path: Optional[str] = None,
        request_timeout_sec: int = 30,
    ) -> None:
        self.port = port
        self.log_all = log_all
        self.request_timeout_sec = request_timeout_sec
        self.state = AppState()
        self.logger = PacketLogger(log_path)
        self.network = NetworkStore(
            network_log_path or self._default_network_log_path(log_path),
            log_path,
        )
        self.iface = None

    def start(self) -> None:
        pub.subscribe(self.on_receive, "meshtastic.receive")
        self.iface = meshtastic.serial_interface.SerialInterface(self.port)
        with self.state.lock:
            self.state.last_action = f"Connected to {self.port}"

    def close(self) -> None:
        self.state.running = False
        try:
            pub.unsubscribe(self.on_receive, "meshtastic.receive")
        except Exception:
            pass
        if self.iface:
            self.iface.close()
        self.logger.close()

    def on_receive(self, packet: dict[str, Any], interface: Any) -> None:
        entry = packet_summary(packet)
        port = entry["type"]
        from_id = entry["from"]

        should_log = self.log_all or port in INTERESTING_PORTS
        if should_log:
            self.logger.write(entry)
            self.network.update(entry)

        with self.state.lock:
            self.state.total_packets += 1
            self.state.by_port[port] += 1
            self.state.by_node[from_id] += 1
            if should_log:
                self.state.logged_packets += 1
            self.state.last_packet = entry
            self.state.recent.appendleft(entry)
            if entry.get("text_message"):
                self.state.text_messages.appendleft(entry)
                channel = entry.get("channel")
                if isinstance(channel, int):
                    self.state.text_channel = channel
            self._track_pending_packet_locked(entry)

    def _track_pending_packet_locked(self, entry: dict[str, Any]) -> None:
        pending = self.state.pending
        if not pending:
            return
        match_kind = self._classify_pending_packet(entry, pending)
        if not match_kind:
            return
        elapsed = time.time() - pending["sent_at"]
        response = dict(entry)
        response["request_kind"] = pending["kind"]
        response["response_time_sec"] = round(elapsed, 1)
        response["match_kind"] = match_kind
        self.state.last_response = response
        self.state.responses.appendleft(response)
        self.state.last_error = ""
        if match_kind == "response":
            self.state.last_action = (
                f"Response {pending['kind']} from {entry['from']} after {elapsed:.1f}s"
            )
            self.state.pending = None
        elif match_kind in ("ack", "nak"):
            routing = entry.get("routing") or {}
            reason = routing.get("error_reason")
            label = "NAK" if match_kind == "nak" else "ACK"
            suffix = f" ({reason})" if reason else ""
            self.state.last_action = (
                f"{label} {pending['kind']} from {entry['from']} after {elapsed:.1f}s{suffix}"
            )
        else:
            self.state.last_action = (
                f"Related {entry['type']} from {entry['from']} after {elapsed:.1f}s"
            )

    def _expire_pending_locked(self) -> None:
        pending = self.state.pending
        if not pending:
            return
        age = time.time() - pending["sent_at"]
        timeout = pending.get("timeout_sec", self.request_timeout_sec)
        if age < timeout:
            return
        self.state.last_action = (
            f"No {pending['kind']} response from {node_id_str(pending['target'])} "
            f"after {timeout}s"
        )
        self.state.last_error = ""
        self.state.pending = None

    def _classify_pending_packet(
        self, entry: dict[str, Any], pending: dict[str, Any]
    ) -> Optional[str]:
        target = node_id_str(pending["target"])
        if entry["type"] == pending["port"] and entry["from"] == target:
            return "response"

        if pending["kind"] == "neighbor":
            neighborinfo = entry.get("neighborinfo") or {}
            if entry["type"] == pending["port"] and neighborinfo.get("node_id") == target:
                return "response"

        decoded = entry.get("decoded") or {}
        request_id = get_nested(decoded, "requestId", "request_id", "requestid")
        if (
            entry["from"] == target
            and entry["type"] in INTERESTING_PORTS
            and pending.get("packet_id") is not None
        ):
            try:
                if request_id is not None and int(request_id) == int(pending["packet_id"]):
                    return "response"
            except (TypeError, ValueError):
                pass

        if entry["type"] == "ROUTING_APP" and pending.get("packet_id") is not None:
            routing = entry.get("routing") or {}
            if request_id is None:
                request_id = routing.get("request_id")
            try:
                is_request_ack = int(request_id) == int(pending["packet_id"])
            except (TypeError, ValueError):
                is_request_ack = False
            if is_request_ack:
                error_reason = routing.get("error_reason")
                return "nak" if error_reason and error_reason != "NONE" else "ack"

        is_direct = entry.get("to") not in ("^all", "!ffffffff", "?", None)
        is_diagnostic = entry["type"] in INTERESTING_PORTS
        if entry["from"] == target and is_direct and is_diagnostic:
            return "related"
        return None

    def snapshot(self) -> dict[str, Any]:
        with self.state.lock:
            self._expire_pending_locked()
            cooldown_remaining = max(0, int(self.state.cooldown_until - time.time() + 0.999))
            return {
                "port": self.port,
                "uptime": int(time.time() - self.state.started_at),
                "total": self.state.total_packets,
                "logged": self.state.logged_packets,
                "by_port": self.state.by_port.most_common(12),
                "by_node": self.state.by_node.most_common(12),
                "recent": list(self.state.recent),
                "text_messages": list(self.state.text_messages),
                "last": self.state.last_packet,
                "last_response": self.state.last_response,
                "responses": list(self.state.responses),
                "sent_requests": list(self.state.sent_requests),
                "last_error": self.state.last_error,
                "last_action": self.state.last_action,
                "pending": dict(self.state.pending) if self.state.pending else None,
                "cooldown_remaining": cooldown_remaining,
                "running": self.state.running,
                "network": self.network.snapshot(),
            }

    @staticmethod
    def _default_network_log_path(log_path: str) -> str:
        directory = os.path.dirname(os.path.abspath(log_path))
        return os.path.join(directory, "network.json")

    def send_telemetry(self, target: int) -> None:
        req = telemetry_pb2.Telemetry()
        req.device_metrics.CopyFrom(telemetry_pb2.DeviceMetrics())
        self._send(
            "telemetry",
            target,
            portnums_pb2.PortNum.TELEMETRY_APP,
            req.SerializeToString(),
            "TELEMETRY_APP",
        )

    def send_neighbor(self, target: int) -> None:
        self._send(
            "neighbor",
            target,
            portnums_pb2.PortNum.NEIGHBORINFO_APP,
            b"",
            "NEIGHBORINFO_APP",
        )

    def send_traceroute(self, target: int) -> None:
        self._send(
            "traceroute",
            target,
            portnums_pb2.PortNum.TRACEROUTE_APP,
            make_traceroute_payload(),
            "TRACEROUTE_APP",
        )

    def send_text(self, text: str) -> None:
        text = text.strip()
        if not text:
            raise ValueError("Message text is empty")
        if not self.iface:
            raise RuntimeError("Interface is not connected")

        with self.state.lock:
            channel = self.state.text_channel
            self.state.last_error = ""
            self.state.last_action = f"Sending text message on channel {channel}"
        packet = self.iface.sendText(text, destinationId="^all", channelIndex=channel)
        packet_id = getattr(packet, "id", None)
        sent = {
            "ts": utc_now_iso(),
            "direction": "tx",
            "type": "TEXT_MESSAGE_APP",
            "kind": "message",
            "from": "me",
            "to": "^all",
            "rx_snr": None,
            "rx_rssi": None,
            "channel": channel,
            "packet_id": packet_id,
            "send_status": "accepted",
            "text_message": {
                "text": text,
                "emoji": None,
                "reply_id": None,
            },
            "payload_len": len(text.encode("utf-8")),
            "want_ack": False,
            "want_response": False,
        }
        with self.state.lock:
            self.state.recent.appendleft(sent)
            self.state.text_messages.appendleft(sent)
            self.state.sent_requests.appendleft(sent)
            packet_label = f" packet {packet_id}" if packet_id is not None else ""
            self.state.last_action = f"Sent text message{packet_label} on channel {channel}"
        self.logger.write(sent)

    def _send(
        self, kind: str, target: int, port_num: int, payload: bytes, response_port: str
    ) -> None:
        if not self.iface:
            raise RuntimeError("Interface is not connected")
        started_at = time.time()
        if not mesh_pb2:
            raise RuntimeError("Meshtastic mesh protobuf is not available")
        packet_id = self.iface._generatePacketId()
        with self.state.lock:
            self._expire_pending_locked()
            cooldown_remaining = self.state.cooldown_until - started_at
            if cooldown_remaining > 0:
                raise RuntimeError(
                    f"Next request available in {int(cooldown_remaining + 0.999)}s"
                )
            self.state.pending = {
                "kind": kind,
                "target": target,
                "port": response_port,
                "sent_at": started_at,
                "timeout_sec": self.request_timeout_sec,
                "packet_id": packet_id,
            }
            self.state.cooldown_until = started_at + self.request_timeout_sec
            self.state.last_error = ""
            sending_action = f"Sending {kind} request to {node_id_str(target)}"
            self.state.last_action = sending_action
        try:
            mesh_packet = mesh_pb2.MeshPacket()
            mesh_packet.channel = 0
            mesh_packet.decoded.payload = payload
            mesh_packet.decoded.portnum = port_num
            mesh_packet.decoded.want_response = True
            mesh_packet.id = packet_id
            mesh_packet.priority = mesh_pb2.MeshPacket.Priority.RELIABLE
            packet = self.iface._sendPacket(mesh_packet, target, wantAck=True)
        except Exception:
            with self.state.lock:
                pending = self.state.pending
                if pending and pending.get("sent_at") == started_at:
                    self.state.pending = None
                    self.state.cooldown_until = 0.0
            raise
        sent_at = time.time()
        packet_id = getattr(packet, "id", packet_id)
        hop_limit = getattr(packet, "hop_limit", None)
        sent_request = {
            "ts": utc_now_iso(),
            "direction": "tx",
            "type": response_port,
            "kind": kind,
            "target": node_id_str(target),
            "to": node_id_str(target),
            "packet_id": packet_id,
            "hop_limit": hop_limit,
            "payload_len": len(payload),
            "want_ack": True,
            "want_response": True,
        }
        with self.state.lock:
            pending = self.state.pending
            if pending and pending.get("sent_at") == started_at:
                pending["sent_at"] = sent_at
                pending["packet_id"] = packet_id
                pending["hop_limit"] = hop_limit
                self.state.cooldown_until = sent_at + self.request_timeout_sec
            self.state.sent_requests.appendleft(sent_request)
            if self.state.last_action == sending_action:
                packet_label = f" packet {packet_id}" if packet_id is not None else ""
                self.state.last_action = (
                    f"Sent {kind}{packet_label} to {node_id_str(target)}"
                )
        self.logger.write(sent_request)

    def handle_command(self, command: str) -> bool:
        command = command.strip()
        parts = command.split()
        if not parts:
            return False
        cmd = parts[0].lower()
        try:
            if cmd in ("q", "quit", "exit"):
                self.state.running = False
            elif cmd in ("t", "telemetry") and len(parts) == 2:
                self.send_telemetry(parse_node_id(parts[1]))
            elif cmd in ("n", "neighbor") and len(parts) == 2:
                self.send_neighbor(parse_node_id(parts[1]))
            elif cmd in ("r", "route", "traceroute") and len(parts) == 2:
                self.send_traceroute(parse_node_id(parts[1]))
            elif cmd in ("m", "msg", "message"):
                text = command[len(parts[0]) :].strip()
                self.send_text(text)
            elif cmd in ("c", "clear"):
                with self.state.lock:
                    self.state.recent.clear()
                    self.state.text_messages.clear()
                    self.state.last_action = "Cleared recent packet list"
            else:
                with self.state.lock:
                    self.state.last_error = f"Unknown command: {command}"
                return False
            return True
        except Exception as exc:
            with self.state.lock:
                self.state.last_error = str(exc)
            return False

    def run_dashboard(self) -> None:
        next_render = 0.0
        while self.state.running:
            self._read_keyboard()
            now = time.time()
            if now >= next_render:
                self._render()
                next_render = now + 1.0
            time.sleep(0.05)

    def _read_keyboard(self) -> None:
        if os.name != "nt":
            return
        import msvcrt

        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            with self.state.lock:
                if ch in ("\r", "\n"):
                    command = self.state.command_buffer
                    self.state.command_buffer = ""
                elif ch == "\b":
                    self.state.command_buffer = self.state.command_buffer[:-1]
                    command = None
                elif ch == "\x03":
                    self.state.running = False
                    command = None
                elif ch.isprintable():
                    self.state.command_buffer += ch
                    command = None
                else:
                    command = None
            if command is not None:
                self.handle_command(command)

    def _render(self) -> None:
        snapshot = self.snapshot()
        with self.state.lock:
            snapshot["command"] = self.state.command_buffer

        os.system("cls" if os.name == "nt" else "clear")
        print("Meshtastic diagnostics")
        print("=" * 78)
        cooldown = snapshot.get("cooldown_remaining", 0)
        cooldown_label = f"{cooldown}s" if cooldown > 0 else "ready"
        print(
            f"Port: {self.port}   Uptime: {snapshot['uptime']}s   "
            f"RX: {snapshot['total']}   Logged: {snapshot['logged']}   "
            f"Cooldown: {cooldown_label}"
        )
        if snapshot["pending"]:
            pending = snapshot["pending"]
            age = time.time() - pending["sent_at"]
            print(
                f"Pending: {pending['kind']} -> {node_id_str(pending['target'])} "
                f"({age:.1f}s)"
            )
        else:
            print("Pending: none")
        if snapshot["last_action"]:
            print(f"Last action: {snapshot['last_action']}")
        if snapshot["last_error"]:
            print(f"Last error:  {snapshot['last_error']}")
        print()

        print("Recent packets")
        print("-" * 78)
        if snapshot["recent"]:
            for entry in snapshot["recent"][:5]:
                print(
                    f"{entry['ts'][-14:]} {entry['from']:12} -> {entry['to']:12} "
                    f"{entry['type']:20} snr={fmt_num(entry.get('rx_snr')):>7} "
                    f"rssi={fmt_num(entry.get('rx_rssi')):>5}"
                )
        else:
            print("Waiting for packets...")
        print()

        print("Text messages")
        print("-" * 78)
        if snapshot["text_messages"]:
            for entry in snapshot["text_messages"][:4]:
                message = (entry.get("text_message") or {}).get("text") or ""
                message = message.replace("\r", " ").replace("\n", " ")
                if len(message) > 52:
                    message = message[:49] + "..."
                direction = entry.get("direction", "rx")
                channel = entry.get("channel")
                channel_label = f" ch={channel}" if channel is not None else ""
                packet_id = entry.get("packet_id")
                id_label = f" id={packet_id}" if packet_id is not None else ""
                reply_id = (entry.get("text_message") or {}).get("reply_id")
                reply_label = f" reply={reply_id}" if reply_id is not None else ""
                print(
                    f"{entry['ts'][-14:]} {direction:2} {entry['from']:12} -> "
                    f"{entry['to']:12}{channel_label:6}{id_label:14}{reply_label:14} {message}"
                )
        else:
            print("No text messages yet")
        print()

        print("Last response")
        print("-" * 78)
        self._print_response(snapshot["last_response"], snapshot["responses"])
        print()

        print("Last packet")
        print("-" * 78)
        self._print_last_packet(snapshot["last"])
        print()
        print("Commands: t NODE | n NODE | r NODE | m TEXT | clear | q")
        print(f"> {snapshot['command']}", end="", flush=True)

    def _print_last_packet(self, entry: Optional[dict[str, Any]]) -> None:
        if not entry:
            print("No packet received yet")
            return
        print(
            f"{entry['ts']}  {entry['from']} -> {entry['to']}  "
            f"{entry['type']}  SNR={fmt_num(entry.get('rx_snr'))} "
            f"RSSI={fmt_num(entry.get('rx_rssi'))}"
        )
        device = entry.get("device")
        if device:
            print(
                "Device: "
                f"battery={fmt_num(device.get('battery'), '%')} "
                f"voltage={fmt_num(device.get('voltage'), 'V')} "
                f"uptime={fmt_num(device.get('uptime_seconds'), 's')} "
                f"ch_util={fmt_num(device.get('channel_utilization'), '%')} "
                f"air_tx={fmt_num(device.get('air_util_tx'), '%')}"
            )
        neighborinfo = entry.get("neighborinfo")
        if neighborinfo:
            neighbors = neighborinfo.get("neighbors") or []
            print(
                f"NeighborInfo: node={neighborinfo.get('node_id')} "
                f"last_sent_by={neighborinfo.get('last_sent_by_id')} "
                f"neighbors={len(neighbors)}"
            )
            for item in sorted(
                neighbors, key=lambda n: n.get("snr") or -999, reverse=True
            )[:6]:
                print(f"  {item['node_id']:12} snr={fmt_num(item.get('snr'))}")
        traceroute = entry.get("traceroute")
        if traceroute:
            route = traceroute.get("route") or []
            print("Route: " + " -> ".join(route))

    def _print_response(
        self, response: Optional[dict[str, Any]], responses: list[dict[str, Any]]
    ) -> None:
        if not response:
            print("No request response yet")
            return
        kind = response.get("request_kind", "response")
        elapsed = response.get("response_time_sec")
        print(f"{kind} response in {fmt_num(elapsed, 's')}")
        self._print_last_packet(response)
        if len(responses) > 1:
            print("Previous responses:")
            for item in responses[1:4]:
                print(
                    f"  {item['ts'][-14:]} {item.get('request_kind', '-'):<10} "
                    f"{item['from']:12} {item['type']:20} "
                    f"snr={fmt_num(item.get('rx_snr'))}"
                )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Meshtastic diagnostics dashboard")
    parser.add_argument(
        "--port",
        default=None,
        help="Serial port, for example COM27. Auto-detected when omitted.",
    )
    parser.add_argument("--log", default="logs/diag.jsonl", help="Log file path")
    parser.add_argument(
        "--network-log",
        default=None,
        help="Persistent network topology JSON path",
    )
    parser.add_argument(
        "--log-all",
        action="store_true",
        help="Log every packet, not only diagnostic packet types",
    )
    parser.add_argument(
        "--request-timeout",
        type=int,
        default=30,
        help="Seconds before request response timeout and next request unlock",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        port = resolve_serial_port(args.port)
    except RuntimeError as exc:
        print(f"Serial port error: {exc}", file=sys.stderr, flush=True)
        return 2
    app = MeshDiagApp(
        port,
        args.log,
        args.log_all,
        network_log_path=args.network_log,
        request_timeout_sec=args.request_timeout,
    )
    try:
        app.start()
        app.run_dashboard()
        return 0
    except Exception as exc:
        print(f"Failed to open Meshtastic serial port {port}: {exc}", file=sys.stderr, flush=True)
        print(format_serial_ports(available_serial_ports()), file=sys.stderr, flush=True)
        return 2
    except KeyboardInterrupt:
        return 0
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
