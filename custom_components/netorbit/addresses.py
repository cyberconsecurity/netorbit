"""Select endpoint addresses without treating presence as address ownership."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from ipaddress import IPv4Address

FRESH_FOR = timedelta(minutes=5)
VERIFIED_FIELD = "Verified address"
MAX_OBSERVATIONS = 8


def address(value: str | None) -> str | None:
    try:
        return str(IPv4Address(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def timestamp(value: str | None) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else None
        return parsed if parsed and parsed.tzinfo else None
    except ValueError:
        return None


@dataclass(frozen=True)
class AddressObservation:
    ip: str
    source: str
    first_seen: datetime
    last_seen: datetime


@dataclass(frozen=True)
class AddressSelection:
    ip: str | None
    observations: tuple[AddressObservation, ...] = ()
    effective_since: datetime | None = None


def note_address(record: dict, ip: str, source: str, when: datetime) -> None:
    """Record a MAC-correlated observation. Reusing the same sample keeps its original time."""
    ip = address(ip)
    if ip is None:
        return
    saved = record.setdefault("address_observations", {})
    key = f"{source}/{ip}"
    previous = saved.get(key, {})
    last_seen = timestamp(previous.get("last_seen"))
    if last_seen and when <= last_seen:
        return
    first_seen = previous["first_seen"] if last_seen and when - last_seen <= FRESH_FOR else when.isoformat()
    saved[key] = {"ip": ip, "source": source, "first_seen": first_seen, "last_seen": when.isoformat()}
    if len(saved) > MAX_OBSERVATIONS:
        del saved[min(saved, key=lambda key: timestamp(saved[key]["last_seen"]))]


def select_address(record: dict, configured: str | None, verification: str, now: datetime) -> AddressSelection:
    """Resolve addresses for a single interface. Legacy hints retain their original precedence."""
    observations = []
    ip, _, stamp = verification.partition("@")
    verified_ip, verified_at = address(ip.strip()), timestamp(stamp.strip())
    verified = verified_ip and verified_ip == configured and verified_at and verified_at <= now
    if verified:
        observations.append(AddressObservation(verified_ip, "administrator", verified_at, verified_at))
    for row in record.get("address_observations", {}).values():
        first_seen, last_seen = timestamp(row.get("first_seen")), timestamp(row.get("last_seen"))
        if first_seen and last_seen and first_seen <= last_seen <= now:
            observations.append(AddressObservation(row["ip"], row["source"], first_seen, last_seen))
    observations.sort(key=lambda row: (row.last_seen, row.source == "administrator"), reverse=True)
    current = [row for row in observations if now - row.last_seen <= FRESH_FOR]
    if len({row.ip for row in current}) > 1:
        return AddressSelection(None, tuple(current))
    if verified or current:
        latest = observations[0]
        # Keep the later address after the evidence ages. Returning to an old verified
        # address on expiry would undo a genuine DHCP change while the device was asleep.
        effective_since = None
        if verified:
            previous = next((row for row in observations if row.ip != latest.ip and row.last_seen > verified_at), None)
            effective_since = max(latest.first_seen, verified_at) if latest.ip != verified_ip or previous else verified_at
            if previous:
                effective_since = max(effective_since, previous.last_seen)
        return AddressSelection(latest.ip, tuple(observations), effective_since)
    return AddressSelection(record.get("ip") or configured)
