from __future__ import annotations

import os
import re
from dataclasses import replace
from pathlib import Path

from .models import Identity, PowerDelivery, PowerOption, SinkRequirement, TypeCAltMode, TypeCCable, TypeCPartner, TypeCPlug, TypeCPort
from .pd import decode_fixed_supply_pdo, parse_int

PORT_FIELDS = (
    "usb_capability", "power_operation_mode", "orientation", "vconn_source", "usb_typec_revision",
    "data_role",
    "power_role",
    "port_type",
    "supported_accessory_modes",
    "usb_power_delivery_revision",
)

PARTNER_FIELDS = (
    "usb_mode", "usb_power_delivery_revision",
    "accessory_mode",
    "supports_usb_power_delivery",
)

CABLE_FIELDS = (
    "usb_power_delivery_revision",
    "type",
    "plug_type",
)

IDENTITY_FIELDS = (
    "id_header",
    "cert_stat",
    "product",
    "product_type_vdo1",
    "product_type_vdo2",
    "product_type_vdo3",
)


def scan(typec_root: Path | str = "/sys/class/typec", pd_root: Path | str = "/sys/class/usb_power_delivery") -> list[TypeCPort]:
    return scan_with_pd(Path(typec_root), Path(pd_root))[0]


def scan_with_pd(typec_root: Path, pd_root: Path) -> tuple[list[TypeCPort], list[PowerDelivery]]:
    ports = [_read_port(path) for path in _port_paths(typec_root)]
    links = {}
    records = {port.name: [] for port in ports}
    for port in ports:
        for node, owner in ((port, "port"), (port.partner, "partner")):
            if node:
                target = _resolve(Path(node.sysfs_path) / "usb_power_delivery")
                if target:
                    links.setdefault(target, set()).add((port.name, owner))

    unmatched = []
    seen = set()
    for path in sorted(_safe_iterdir(pd_root)):
        target = _resolve(path)
        if not target or target in seen:
            continue
        seen.add(target)
        owners = links.get(target)
        if owners:
            name, owner = next(iter(owners)) if len(owners) == 1 else (None, "unknown")
        else:
            name, owner = _infer_owner(target, records)
        source = target / "source-capabilities"
        offers = (_read_source_capability_directory(source) if _is_dir(source)
                  else _parse_source_capabilities(_read_text(source)))
        sinks = _read_sinks(target / "sink-capabilities")
        revision = _read_text(target / "revision")
        version = _read_text(target / "version")
        if offers or sinks or revision or version:
            record = PowerDelivery(target.name, owner, revision, version, offers, sinks)
            records.get(name, unmatched).append(record)

    enriched = []
    for port in ports:
        devices = records[port.name]
        # Keep the legacy list for a single endpoint. Never pool both ends.
        sources = [device for device in devices if device.source_capabilities]
        offers = sources[0].source_capabilities if len(sources) == 1 else []
        enriched.append(replace(port, power_delivery=devices, source_capabilities=offers))
    return enriched, unmatched


def _resolve(path: Path) -> Path | None:
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def _is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _infer_owner(target: Path, ports: dict) -> tuple[str | None, str]:
    names = {part.split("-")[0] for part in target.parts
             if re.fullmatch(r"port[0-9]+(?:-partner|-source)?", part)}
    if not names:
        return os.environ.get("WHATCABLE_PD_PORT"), "unknown"
    if len(names) != 1 or not names.issubset(ports):
        return None, "unknown"
    name = names.pop()
    if f"{name}-partner" in target.parts:
        return name, "partner"
    return name, "port" if target.parent.name == name else "unknown"


def _usb_modes(value: str | None) -> tuple[list[str], str | None]:
    tokens = (value or "").split()
    selected = [word[1:-1] for word in tokens if word.startswith("[") and word.endswith("]")]
    return [word.strip("[]") for word in tokens], selected[0] if len(selected) == 1 else None


def _port_paths(typec_root: Path) -> list[Path]:
    return sorted(
        path for path in _safe_iterdir(typec_root)
        if re.fullmatch(r"port[0-9]+", path.name) and _is_dir(path)
    )


def _read_port(path: Path) -> TypeCPort:
    raw = _read_fields(path, PORT_FIELDS)
    partner = _read_partner(path)
    cable = _read_cable(path)
    plug = _read_plug(path)

    modes, default = _usb_modes(raw.get("usb_capability"))
    return TypeCPort(
        usb_capability=modes, default_usb_mode=default,
        alt_modes=_read_alt_modes(path),
        power_operation_mode=raw.get("power_operation_mode"),
        orientation=raw.get("orientation"),
        vconn_source=raw.get("vconn_source"),
        usb_typec_revision=raw.get("usb_typec_revision"),
        name=path.name,
        sysfs_path=str(path),
        data_role=raw.get("data_role"),
        power_role=raw.get("power_role"),
        port_type=raw.get("port_type"),
        supported_accessory_modes=raw.get("supported_accessory_modes"),
        usb_power_delivery_revision=raw.get("usb_power_delivery_revision"),
        raw=raw,
        partner=partner,
        cable=cable,
        plug=plug,
    )


def _read_partner(port_path: Path) -> TypeCPartner | None:
    path = _first_existing_child(port_path, f"{port_path.name}-partner")
    if path is None:
        return None

    raw = _read_fields(path, PARTNER_FIELDS)
    alt_modes = _read_alt_modes(path)
    modes, active = _usb_modes(raw.get("usb_mode"))
    return TypeCPartner(
        usb_modes=modes, active_usb_mode=active,
        usb_power_delivery_revision=raw.get("usb_power_delivery_revision"),
        name=path.name,
        sysfs_path=str(path),
        accessory_mode=raw.get("accessory_mode"),
        supports_usb_power_delivery=_parse_bool(raw.get("supports_usb_power_delivery")),
        identity=_read_identity(path / "identity"),
        alt_modes=alt_modes,
        raw=raw,
    )


def _read_cable(port_path: Path) -> TypeCCable | None:
    path = _first_existing_child(port_path, f"{port_path.name}-cable")
    if path is None:
        return None

    raw = _read_fields(path, CABLE_FIELDS)
    return TypeCCable(
        usb_power_delivery_revision=raw.get("usb_power_delivery_revision"),
        name=path.name,
        sysfs_path=str(path),
        cable_type=raw.get("type"),
        active=_parse_cable_active(raw.get("type")),
        identity=_read_identity(path / "identity"),
        raw=raw,
    )


def _read_plug(port_path: Path) -> TypeCPlug | None:
    cable = _first_existing_child(port_path, f"{port_path.name}-cable")
    path = _first_existing_child(cable, f"{port_path.name}-plug0") if cable else None
    if path is None:
        path = _first_existing_child(port_path, f"{port_path.name}-plug0")
    if path is None:
        return None

    return TypeCPlug(
        name=path.name,
        sysfs_path=str(path),
        identity=_read_identity(path / "identity"),
        alt_modes=_read_alt_modes(path),
        raw=_read_fields(path, ("number_of_alternate_modes",)),
    )


def _first_existing_child(port_path: Path, name: str) -> Path | None:
    candidates = [
        port_path / name,
        port_path.parent / name,
    ]
    for candidate in candidates:
        if _is_dir(candidate):
            return candidate
    return None


def _read_alt_modes(path: Path) -> list[TypeCAltMode]:
    modes: list[TypeCAltMode] = []
    for child in sorted(_safe_iterdir(path)):
        if not _is_dir(child) or not re.fullmatch(re.escape(path.name) + r"(?:\.|-mode)[0-9]+", child.name):
            continue
        fields = _read_fields(child, ("description", "mode", "svid", "vdo", "active", "priority", "supported_roles"))
        index = parse_int(fields.get("mode"))
        if index is not None:
            nested = _read_fields(child / f"mode{index}", ("description", "supported_roles", "active", "vdo"))
            fields = nested | fields
        modes.append(
            TypeCAltMode(
                name=child.name,
                sysfs_path=str(child),
                priority=parse_int(fields.get("priority")),
                supported_roles=fields.get("supported_roles"),
                description=fields.get("description") or None,
                svid=_parse_hex_int(fields.get("svid")),
                mode=index,
                vdo=parse_int(fields.get("vdo")),
                active=_parse_bool(fields.get("active")),
                raw=fields,
            )
        )
    return modes


def _read_identity(path: Path) -> Identity | None:
    if not _is_dir(path):
        return None

    raw = _read_fields(path, IDENTITY_FIELDS)
    if not raw:
        return None

    return Identity(
        id_header=parse_int(raw.get("id_header")),
        cert_stat=parse_int(raw.get("cert_stat")),
        product=parse_int(raw.get("product")),
        product_type_vdo1=parse_int(raw.get("product_type_vdo1")),
        product_type_vdo2=parse_int(raw.get("product_type_vdo2")),
        product_type_vdo3=parse_int(raw.get("product_type_vdo3")),
        raw=raw,
    )


def _quantity(path: Path, unit: str) -> int | None:
    value = _read_text(path)
    if value:
        match = re.fullmatch(r"([0-9]{1,10})(?:" + unit + r")?", value)
        if match:
            return int(match[1]) or None
    return None


def _read_sinks(path: Path) -> list[SinkRequirement]:
    sinks = []
    for entry in sorted(_safe_iterdir(path), key=_pdo_sort_key):
        kind = entry.name.partition(":")[2]
        if kind == "spr_adjustable_voltage_supply":
            for option in _adjustable_voltage_options(entry):
                sinks.append(SinkRequirement(kind, option.voltage_mv, option.min_voltage_mv,
                                             max_current_ma=option.max_current_ma))
            continue
        if kind not in {"fixed_supply", "variable_supply", "battery", "programmable_supply"}:
            continue
        fixed = kind == "fixed_supply"
        voltage = _quantity(entry / ("voltage" if fixed else "maximum_voltage"), "mV")
        minimum = None if fixed else _quantity(entry / "minimum_voltage", "mV")
        if not voltage or (not fixed and (not minimum or minimum > voltage)):
            continue
        if kind == "battery":
            if power := _quantity(entry / "operational_power", "mW"):
                sinks.append(SinkRequirement(kind, voltage, minimum, operational_power_mw=power))
        elif kind == "programmable_supply":
            if current := _quantity(entry / "maximum_current", "mA"):
                sinks.append(SinkRequirement(kind, voltage, minimum, max_current_ma=current))
        elif current := _quantity(entry / "operational_current", "mA"):
            sinks.append(SinkRequirement(kind, voltage, minimum, operational_current_ma=current))
    return sinks


def _read_source_capability_directory(path: Path) -> list[PowerOption]:
    options: list[PowerOption] = []
    entries = sorted(_safe_iterdir(path), key=_pdo_sort_key)
    for entry in entries:
        _, separator, supply_type = entry.name.partition(":")
        if not separator or not _is_dir(entry):
            continue
        if supply_type == "fixed_supply":
            option = _current_based_option(entry, supply_type, "voltage")
            if option is not None:
                options.append(option)
        elif supply_type in {"variable_supply", "programmable_supply"}:
            option = _current_based_option(entry, supply_type, "maximum_voltage")
            if option is not None:
                options.append(option)
        elif supply_type == "battery":
            option = _battery_option(entry)
            if option is not None:
                options.append(option)
        elif supply_type == "spr_adjustable_voltage_supply":
            options.extend(_adjustable_voltage_options(entry))
    return options


def _current_based_option(path: Path, supply_type: str, voltage_field: str) -> PowerOption | None:
    voltage_mv = _quantity(path / voltage_field, "mV")
    current_ma = _quantity(path / "maximum_current", "mA")
    if voltage_mv is None or voltage_mv <= 0 or current_ma is None or current_ma <= 0:
        return None
    min_voltage_mv = _quantity(path / "minimum_voltage", "mV")
    if supply_type != "fixed_supply" and (not min_voltage_mv or min_voltage_mv > voltage_mv):
        return None
    return PowerOption(
        voltage_mv=voltage_mv,
        min_voltage_mv=min_voltage_mv,
        max_current_ma=current_ma,
        max_power_mw=voltage_mv * current_ma // 1000,
        supply_type=supply_type,
    )


def _battery_option(path: Path) -> PowerOption | None:
    voltage_mv = _quantity(path / "maximum_voltage", "mV")
    power_mw = _quantity(path / "maximum_power", "mW")
    minimum = _quantity(path / "minimum_voltage", "mV")
    if not voltage_mv or not power_mw or not minimum or minimum > voltage_mv:
        return None
    return PowerOption(
        voltage_mv=voltage_mv,
        min_voltage_mv=minimum,
        max_current_ma=None,
        max_power_mw=power_mw,
        supply_type="battery",
    )


def _adjustable_voltage_options(path: Path) -> list[PowerOption]:
    ranges = (
        (9_000, 15_000, "maximum_current_9V_to_15V"),
        (15_000, 20_000, "maximum_current_15V_to_20V"),
    )
    options: list[PowerOption] = []
    for minimum_mv, maximum_mv, current_field in ranges:
        current_ma = _quantity(path / current_field, "mA")
        if current_ma is None or current_ma <= 0:
            continue
        options.append(
            PowerOption(
                voltage_mv=maximum_mv,
                min_voltage_mv=minimum_mv,
                max_current_ma=current_ma,
                max_power_mw=maximum_mv * current_ma // 1000,
                supply_type="spr_adjustable_voltage_supply",
            )
        )
    return options


def _pdo_sort_key(path: Path) -> tuple[int, str]:
    position, _, _ = path.name.partition(":")
    try:
        return int(position), path.name
    except ValueError:
        return 2**31 - 1, path.name


def _parse_source_capabilities(text: str | None) -> list[PowerOption]:
    if not text:
        return []

    options: list[PowerOption] = []
    for token in text.replace(",", " ").split():
        value = parse_int(token)
        if value is None:
            continue
        option = decode_fixed_supply_pdo(value)
        if option is not None:
            options.append(option)
    return options


def _read_fields(path: Path, fields: tuple[str, ...]) -> dict[str, str]:
    values: dict[str, str] = {}
    for field in fields:
        value = _read_text(path / field)
        if value is not None:
            values[field] = value
    return values


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (FileNotFoundError, IsADirectoryError, PermissionError, OSError, UnicodeDecodeError):
        return None


def _safe_iterdir(path: Path) -> list[Path]:
    try:
        return list(path.iterdir())
    except (FileNotFoundError, PermissionError, OSError):
        return []


def _parse_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    text = value.strip().lower()
    if text in {"1", "yes", "true", "y"}:
        return True
    if text in {"0", "no", "false", "n"}:
        return False
    return None


def _parse_cable_active(value: str | None) -> bool | None:
    if value is None:
        return None
    cable_type = value.strip().lower()
    if cable_type == "active":
        return True
    if cable_type == "passive":
        return False
    return None


def _parse_hex_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value.strip(), 16)
    except ValueError:
        return None
