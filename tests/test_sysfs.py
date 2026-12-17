from dataclasses import replace
from pathlib import Path

import pytest

from whatcable_linux.altmode import CableAltModeCompatibility, cable_altmode_compatibility
from whatcable_linux.models import PowerOption
from whatcable_linux.summary import summarize_port
from whatcable_linux.sysfs import scan


def write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def test_scan_typec_fixture(tmp_path: Path) -> None:
    typec = tmp_path / "typec"
    pd = tmp_path / "usb_power_delivery"

    write(typec / "port0" / "power_role", "source\n")
    write(typec / "port0" / "data_role", "host\n")
    write(typec / "port0" / "port_type", "dual\n")
    write(typec / "port0" / "port0-partner" / "supports_usb_power_delivery", "yes\n")
    write(typec / "port0" / "port0-partner" / "identity" / "id_header", "0x40001234\n")
    write(typec / "port0" / "port0-partner" / "identity" / "product", "0x00005678\n")
    write(typec / "port0" / "port0-partner" / "port0-partner.0" / "description", "DisplayPort\n")
    write(typec / "port0" / "port0-partner" / "port0-partner.0" / "svid", "ff01\n")
    write(typec / "port0" / "port0-partner" / "port0-partner.0" / "mode", "1\n")
    write(typec / "port0" / "port0-partner" / "port0-partner.0" / "vdo", "0x00000040\n")
    write(typec / "port0" / "port0-cable" / "type", "passive\n")
    write(typec / "port0" / "port0-cable" / "identity" / "id_header", "0x18004321\n")
    write(typec / "port0" / "port0-cable" / "identity" / "product_type_vdo1", "0x00000242\n")
    write(pd / "port0-source" / "source-capabilities", "0x0001912c 0x000641f4\n")

    ports = scan(typec, pd)

    assert len(ports) == 1
    port = ports[0]
    assert port.name == "port0"
    assert port.partner is not None
    assert port.cable is not None
    assert port.cable.cable_type == "passive"
    assert port.cable.active is False
    assert port.partner.alt_modes[0].svid == 0xFF01
    assert port.partner.alt_modes[0].mode == 1
    assert len(port.source_capabilities) == 2

    summary = summarize_port(port)
    assert summary.headline == "USB-C power source · 100W"
    assert "Cable speed: USB 3.2 Gen 2 (10 Gbps)" in summary.bullets
    assert "Alt mode: DisplayPort (advertised by device; cable compatibility: Yes)" in summary.bullets


def _write_altmode(
    root: Path,
    parent: str,
    *,
    description: str = "DisplayPort",
    svid: str = "ff01",
    mode: int = 1,
    vdo: int = 0x40,
) -> None:
    path = root / "port0" / parent / f"{parent}.0"
    write(path / "description", f"{description}\n")
    write(path / "svid", f"{svid}\n")
    write(path / "mode", f"{mode}\n")
    write(path / "vdo", f"0x{vdo:08x}\n")


def _scan_altmode_fixture(
    tmp_path: Path,
    *,
    id_header: int | None,
    cable_vdo: int | None = None,
    partner_vdo: int = 0x40,
    plug_altmode: bool = False,
):
    typec = tmp_path / "typec"
    _write_altmode(typec, "port0-partner", vdo=partner_vdo)
    write(typec / "port0" / "port0-cable" / "type", "passive\n")
    if id_header is not None:
        write(
            typec / "port0" / "port0-cable" / "identity" / "id_header",
            f"0x{id_header:08x}\n",
        )
    if cable_vdo is not None:
        write(
            typec / "port0" / "port0-cable" / "identity" / "product_type_vdo1",
            f"0x{cable_vdo:08x}\n",
        )
    if plug_altmode:
        _write_altmode(typec, "port0-plug0")
        (typec / "port0" / "port0-plug0").rename(
            typec / "port0" / "port0-cable" / "port0-plug0"
        )
    return scan(typec, tmp_path / "missing-pd")[0]


@pytest.mark.parametrize(
    ("id_header", "cable_vdo", "expected"),
    [
        (None, None, CableAltModeCompatibility.UNKNOWN),
        (0, None, CableAltModeCompatibility.UNSUPPORTED),
        (0x18000001, 0, CableAltModeCompatibility.UNSUPPORTED),
        (0x18000001, 2, CableAltModeCompatibility.SUPPORTED),
        (0x20000001, 2, CableAltModeCompatibility.UNSUPPORTED),
    ],
)
def test_cable_altmode_compatibility_states(
    tmp_path: Path,
    id_header: int | None,
    cable_vdo: int | None,
    expected: CableAltModeCompatibility,
) -> None:
    port = _scan_altmode_fixture(
        tmp_path,
        id_header=id_header,
        cable_vdo=cable_vdo,
    )

    assert port.partner is not None
    assert cable_altmode_compatibility(port, port.partner.alt_modes[0]) is expected


def test_active_cable_matching_sop_prime_altmode_is_supported(tmp_path: Path) -> None:
    port = _scan_altmode_fixture(
        tmp_path,
        id_header=0x20000001,
        cable_vdo=0,
        plug_altmode=True,
    )

    assert port.partner is not None
    assert port.plug is not None
    assert port.plug.alt_modes[0].svid == 0xFF01
    assert cable_altmode_compatibility(
        port, port.partner.alt_modes[0]
    ) is CableAltModeCompatibility.SUPPORTED


def test_displayport_captive_cable_skips_compatibility_check(tmp_path: Path) -> None:
    port = _scan_altmode_fixture(
        tmp_path,
        id_header=0,
        partner_vdo=0,
    )

    assert port.partner is not None
    assert cable_altmode_compatibility(
        port, port.partner.alt_modes[0]
    ) is CableAltModeCompatibility.SUPPORTED


def test_summary_distinguishes_advertised_mode_from_incompatible_cable(tmp_path: Path) -> None:
    port = _scan_altmode_fixture(
        tmp_path,
        id_header=0x18000001,
        cable_vdo=0,
    )

    summary = summarize_port(port)

    assert "Alt mode: DisplayPort (advertised by device; cable compatibility: No)" in summary.bullets
    assert "Cable speed: USB 2.0 (480 Mbps)" in summary.bullets
    assert summary.subtitle == "The device advertises an alternate mode, but the cable is incompatible."


def test_summary_surfaces_blocked_altmode_for_power_source(tmp_path: Path) -> None:
    port = _scan_altmode_fixture(
        tmp_path,
        id_header=0x18000001,
        cable_vdo=0,
    )
    port = replace(
        port,
        source_capabilities=[
            PowerOption(
                voltage_mv=20_000,
                max_current_ma=3_000,
                max_power_mw=60_000,
            )
        ],
    )

    summary = summarize_port(port)

    assert summary.headline == "USB-C power source · 60W"
    assert summary.subtitle == (
        "The cable blocks an alternate mode advertised by the device."
    )


def test_scan_missing_roots(tmp_path: Path) -> None:
    assert scan(tmp_path / "missing-typec", tmp_path / "missing-pd") == []


@pytest.mark.parametrize("units", [True, False])
def test_scan_current_power_delivery_sysfs_abi(tmp_path: Path, units: bool) -> None:
    typec = tmp_path / "typec"
    pd = tmp_path / "usb_power_delivery"
    write(typec / "port0" / "power_role", "source\n")
    write(typec / "port0" / "port0-partner" / "supports_usb_power_delivery", "yes\n")

    pd_device = tmp_path / "devices" / "port0" / "port0-partner" / "pd0"
    pd.mkdir()
    pd_device.mkdir(parents=True)
    (pd / "pd0").symlink_to(pd_device, target_is_directory=True)
    capabilities = pd_device / "source-capabilities"
    write(capabilities / "1:fixed_supply" / "voltage", "5000\n")
    write(capabilities / "1:fixed_supply" / "maximum_current", "3000\n")
    write(capabilities / "2:variable_supply" / "minimum_voltage", "5000\n")
    write(capabilities / "2:variable_supply" / "maximum_voltage", "12000\n")
    write(capabilities / "2:variable_supply" / "maximum_current", "3000\n")
    write(capabilities / "3:battery" / "minimum_voltage", "9000\n")
    write(capabilities / "3:battery" / "maximum_voltage", "20000\n")
    write(capabilities / "3:battery" / "maximum_power", "60000\n")
    write(capabilities / "4:programmable_supply" / "minimum_voltage", "3300\n")
    write(capabilities / "4:programmable_supply" / "maximum_voltage", "11000\n")
    write(capabilities / "4:programmable_supply" / "maximum_current", "5000\n")
    write(
        capabilities / "5:spr_adjustable_voltage_supply" / "maximum_current_9V_to_15V",
        "3000\n",
    )
    write(
        capabilities / "5:spr_adjustable_voltage_supply" / "maximum_current_15V_to_20V",
        "2000\n",
    )

    if units:
        for attr in capabilities.glob("*/*"):
            unit = "mV" if "voltage" in attr.name else "mA" if "current" in attr.name else "mW"
            write(attr, attr.read_text().strip() + unit + "\n")
        write(capabilities / "6:fixed_supply" / "voltage", "5000mA")
        write(capabilities / "6:fixed_supply" / "maximum_current", "3000mA")
    port = scan(typec, pd)[0]

    assert [option.supply_type for option in port.source_capabilities] == [
        "fixed_supply",
        "variable_supply",
        "battery",
        "programmable_supply",
        "spr_adjustable_voltage_supply",
        "spr_adjustable_voltage_supply",
    ]
    assert [option.detail_label for option in port.source_capabilities] == [
        "5V @ 3.00A (15W)",
        "5–12V @ 3.00A (36W)",
        "9–20V (60W)",
        "3.3–11V @ 5.00A (55W)",
        "9–15V @ 3.00A (45W)",
        "15–20V @ 2.00A (40W)",
    ]
    assert summarize_port(port).headline == "USB-C power source · 60W"


def test_scan_ignores_typec_directory_removed_during_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    typec = tmp_path / "typec"
    typec.mkdir()
    original_iterdir = Path.iterdir

    def disappearing_iterdir(path: Path):
        if path == typec:
            raise FileNotFoundError(path)
        return original_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", disappearing_iterdir)

    assert scan(typec, tmp_path / "missing-pd") == []


def test_pd_links_and_sink_requirements(tmp_path):
    from whatcable_linux.sysfs import scan_with_pd

    root, pd = tmp_path / "typec", tmp_path / "pd"
    local = root / "port0"
    partner = local / "port0-partner"
    partner.mkdir(parents=True)
    other = root / "port1"
    other.mkdir()
    for node, name, current in ((local, "pd0", "1000mA"), (partner, "pd1", "3000mA")):
        device = pd / name
        offer = device / "source-capabilities/1:fixed_supply"
        write(offer / "voltage", "5000mV")
        write(offer / "maximum_current", current)
        (node / "usb_power_delivery").symlink_to(device)
    (pd / "alias").symlink_to(pd / "pd1")
    write(pd / "pd1/revision", "3.1")
    write(pd / "pd1/version", "1.0")
    sink = pd / "pd0/sink-capabilities/1:fixed_supply"
    write(sink / "voltage", "5000mV")
    write(sink / "operational_current", "2500mA")
    ports, orphan = scan_with_pd(root, pd)
    assert not orphan and not ports[1].power_delivery
    assert not ports[0].source_capabilities
    devices = {item.owner: item for item in ports[0].power_delivery}
    assert len(ports[0].power_delivery) == 2
    assert devices["port"].sink_capabilities[0].operational_current_ma == 2500
    assert devices["partner"].source_capabilities[0].max_power_mw == 15000
    assert devices["partner"].revision == "3.1"
    assert devices["partner"].version == "1.0"
    (other / "usb_power_delivery").symlink_to(pd / "pd1")
    ports, orphan = scan_with_pd(root, pd)
    assert [item.name for item in orphan] == ["pd1"]
    assert ports[0].source_capabilities[0].max_power_mw == 5000
    (pd / "pd1").rename(tmp_path / "gone")
    ports, orphan = scan_with_pd(root, pd)
    assert not orphan and not ports[1].power_delivery


def test_port_mode_details(tmp_path):
    from whatcable_linux.summary import connection_details

    root = tmp_path / "typec"
    port = root / "port0"
    write(port / "usb_capability", "usb2 usb3 [usb4]")
    write(port / "power_operation_mode", "usb_power_delivery")
    write(port / "port0-partner/usb_mode", "[usb2] usb5")
    write(port / "port0.0/mode", "1")
    write(port / "port0.0/svid", "ff01")
    write(port / "port0.0/priority", "0")
    write(port / "port0.0/active", "no")
    write(port / "port0.0/mode1/supported_roles", "source sink")
    write(port / "port0.0/mode1/description", "DisplayPort")
    _write_altmode(root, "port0-partner")
    ports = scan(root, tmp_path / "pd")
    assert len(ports) == 1
    details = dict(connection_details(ports[0]))
    assert details["Default USB mode"] == "usb4"
    assert details["Active USB mode"] == "usb2"
    assert details["Power mode"] == "USB Power Delivery"
    assert "priority 0 (lower is preferred) · source sink · inactive · also advertised" in details["Port mode · DisplayPort"]
    write(port / "port0-partner/usb_mode", "usb5")
    write(port / "port0.0/mode", "2")
    updated = scan(root, tmp_path / "pd")[0]
    assert updated.partner.usb_modes == ["usb5"]
    assert updated.partner.active_usb_mode is None
    assert any("device support unknown" in line for line in summarize_port(updated).bullets)


def test_incomplete_plug_modes_do_not_rule_out_display(tmp_path):
    _scan_altmode_fixture(tmp_path, id_header=0x20000001)
    plug = tmp_path / "typec/port0/port0-cable/port0-plug0"
    write(plug / "number_of_alternate_modes", "1")
    port = scan(tmp_path / "typec", tmp_path / "pd")[0]
    assert cable_altmode_compatibility(port, port.partner.alt_modes[0]) is CableAltModeCompatibility.UNKNOWN


def test_denied_pd_field_does_not_hide_siblings(tmp_path, monkeypatch):
    root = tmp_path / "typec/port0"
    root.mkdir(parents=True)
    device = tmp_path / "pd/port0-source"
    sink = device / "sink-capabilities/1:battery"
    write(sink / "operational_power", "60000mW")
    write(sink / "minimum_voltage", "9000mV")
    write(sink / "maximum_voltage", "20000mV")
    write(device / "revision", "3.0")
    original = Path.read_text

    def read(path, **kwargs):
        if path.name == "revision":
            raise PermissionError
        return original(path, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    record = scan(root.parent, device.parent)[0].power_delivery[0]
    assert record.revision is None
    assert record.sink_capabilities[0].operational_power_mw == 60000
