from __future__ import annotations

from .altmode import CableAltModeCompatibility, cable_altmode_compatibility
from .models import PortSummary, PowerDelivery, TypeCPort
from .pd import decode_cable_vdo, decode_id_header
from .usb_sysfs import usb_speed_label


def connection_details(port: TypeCPort) -> list[tuple[str, str]]:
    partner = port.partner
    power_mode = {
        "usb_power_delivery": "USB Power Delivery",
        "default": "Default USB current",
        "1.5A": "USB Type-C · 1.5 A",
        "3.0A": "USB Type-C · 3 A",
    }.get(port.power_operation_mode, port.power_operation_mode)
    values = [
        ("Port USB modes", ", ".join(port.usb_capability)),
        ("Default USB mode", port.default_usb_mode),
        ("Device USB modes", ", ".join(partner.usb_modes) if partner else None),
        ("Active USB mode", partner.active_usb_mode if partner else None),
        ("Power mode", power_mode),
        ("Orientation", port.orientation),
        ("VCONN source", port.vconn_source),
        ("USB Type-C revision", port.usb_typec_revision),
        ("Device PD revision", partner.usb_power_delivery_revision if partner else None),
        ("Cable PD revision", port.cable.usb_power_delivery_revision if port.cable else None),
    ]
    rows = [(key, value) for key, value in values if value]
    if partner:
        rows.extend((f"Negotiated speed · {name}", usb_speed_label(speed))
                    for name, speed in partner.usb_speeds_mbps.items())
    for mode in port.alt_modes:
        facts = []
        if mode.priority is not None:
            facts.append(f"priority {mode.priority} (lower is preferred)")
        if mode.supported_roles:
            facts.append(mode.supported_roles)
        if mode.active is not None:
            facts.append("active" if mode.active else "inactive")
        if partner:
            match = mode.svid is not None and mode.mode is not None and any(
                (other.svid, other.mode) == (mode.svid, mode.mode) for other in partner.alt_modes
            )
            facts.append("also advertised by device" if match else "device support unknown")
        rows.append((f"Port mode · {mode.label}", " · ".join(facts) or "Advertised"))
    return rows


def pd_title(record: PowerDelivery) -> str:
    owner = {"partner": "Connected device", "port": "Local port", "unknown": "Unknown endpoint"}[record.owner]
    return f"{owner} · {record.name}"


def pd_details(record: PowerDelivery, *, include_offers: bool = True) -> list[tuple[str, str]]:
    rows = []
    if record.revision:
        rows.append(("PD revision", record.revision))
    if record.version:
        rows.append(("PD version", record.version))
    offers = record.source_capabilities if include_offers else []
    for label, options in (("Offers", offers), ("Accepts", record.sink_capabilities)):
        for option in options:
            supply = option.supply_type.replace("_", " ")
            rows.append((f"{label} · {supply}", option.detail_label))
    return rows


def summarize_port(port: TypeCPort) -> PortSummary:
    bullets = [f"{key}: {value}" for key, value in connection_details(port)]
    for record in port.power_delivery:
        bullets.append(pd_title(record))
        bullets.extend(f"{key}: {value}" for key, value in pd_details(record))
    connected = port.partner is not None or port.cable is not None
    if not connected:
        return PortSummary(
            status="empty",
            headline="Nothing connected",
            subtitle=f"Plug a cable into {port.name} to see what it exposes.",
            bullets=bullets,
        )

    altmode_compatibilities = [
        cable_altmode_compatibility(port, altmode)
        for altmode in port.partner.alt_modes
    ] if port.partner else []

    if port.power_role:
        bullets.append(f"Power role: {port.power_role}")
    if port.data_role:
        bullets.append(f"Data role: {port.data_role}")
    if port.partner and port.partner.accessory_mode:
        bullets.append(f"Accessory mode: {port.partner.accessory_mode}")
    if port.partner and port.partner.alt_modes:
        for altmode in port.partner.alt_modes:
            compatibility = cable_altmode_compatibility(port, altmode)
            compatibility_label = {
                CableAltModeCompatibility.SUPPORTED: "Yes",
                CableAltModeCompatibility.UNSUPPORTED: "No",
                CableAltModeCompatibility.UNKNOWN: "Unknown",
            }[compatibility]
            bullets.append(
                f"Alt mode: {altmode.label} (advertised by device; "
                f"cable compatibility: {compatibility_label})"
            )

    if port.source_capabilities and not port.power_delivery:
        best = max(port.source_capabilities, key=lambda option: option.max_power_mw)
        bullets.append(f"Source advertises up to {best.watts_label}")
        bullets.extend(
            option.detail_label
            for option in port.source_capabilities
        )

    if port.cable and port.cable.identity:
        cable_identity = port.cable.identity
        if cable_identity.id_header is not None:
            header = decode_id_header(cable_identity.id_header)
            bullets.append(f"Cable identity: {header.product_label}")
        cable_vdo_raw = next(
            (
                value
                for value in (
                    cable_identity.product_type_vdo1,
                    cable_identity.product_type_vdo2,
                    cable_identity.product_type_vdo3,
                )
                if value is not None
            ),
            None,
        )
        if cable_vdo_raw is not None:
            cable_vdo = decode_cable_vdo(cable_vdo_raw, active=port.cable.active is True)
            bullets.append(f"Cable speed: {cable_vdo.speed_label}")
            bullets.append(
                f"Cable current: {cable_vdo.current_label} at up to "
                f"{cable_vdo.max_volts}V (~{cable_vdo.max_watts}W)"
            )
        elif port.cable.identity.raw:
            bullets.append("Cable identity is exposed, but no cable VDO was found")

    if port.partner and port.partner.identity and port.partner.identity.id_header is not None:
        header = decode_id_header(port.partner.identity.id_header)
        bullets.append(f"Connected device: {header.product_label}")

    if port.cable and port.cable.active is not None:
        bullets.append("Active cable" if port.cable.active else "Passive cable")

    offers = [option for record in port.power_delivery if record.owner == "partner"
              for option in record.source_capabilities]
    if not offers and not any(record.owner == "port" for record in port.power_delivery):
        offers = port.source_capabilities
    if offers:
        best = max(offers, key=lambda option: option.max_power_mw)
        headline = f"USB-C power source · {best.watts_label}"
        status = "source"
        if CableAltModeCompatibility.UNSUPPORTED in altmode_compatibilities:
            subtitle = "The cable blocks an alternate mode advertised by the device."
        else:
            subtitle = "Power Delivery source capabilities are available."
    elif port.partner and port.partner.alt_modes:
        headline = "USB-C alt mode device"
        status = "display"
        if CableAltModeCompatibility.UNSUPPORTED in altmode_compatibilities:
            subtitle = "The device advertises an alternate mode, but the cable is incompatible."
        elif all(value is CableAltModeCompatibility.SUPPORTED for value in altmode_compatibilities):
            subtitle = "The device advertises an alternate mode and the cable does not prevent it."
        else:
            subtitle = "The device advertises an alternate mode; cable compatibility is unknown."
    elif port.cable and port.cable.identity:
        headline = "USB-C cable with identity"
        status = "cable"
        subtitle = "The kernel exposes cable e-marker data."
    elif port.partner:
        headline = "USB-C device connected"
        status = "device"
        subtitle = "A partner is present, but detailed capabilities are limited."
    else:
        headline = "USB-C cable connected"
        status = "cable"
        subtitle = "A cable is present, but detailed capabilities are limited."

    return PortSummary(status=status, headline=headline, subtitle=subtitle, bullets=bullets)
