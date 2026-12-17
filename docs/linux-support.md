# What Linux tells WhatCable

The [Type-C ABI](https://github.com/torvalds/linux/blob/v7.3/Documentation/ABI/testing/sysfs-class-typec)
and [Power Delivery ABI](https://github.com/torvalds/linux/blob/v7.3/Documentation/ABI/testing/sysfs-class-usb_power_delivery)
documents were identical in Linux 7.3 and 7.4-rc7. Drivers still vary in
what they expose, so WhatCable checks individual files on each refresh.

## Power Delivery

The [kernel PD driver](https://github.com/torvalds/linux/blob/v7.3/drivers/usb/typec/pd.c)
writes units such as `5000mV` and `3000mA`. WhatCable reads these as a
15 W offer. It also accepts bare numbers for older drivers. A malformed
entry is skipped independently of the other options.

A port and its partner can each advertise power in both directions.
**Offers** lists source limits. **Accepts** lists sink requirements, including
operational power or current for conventional supplies and current limits
for programmable supplies. Neither measures what flows through the cable.

WhatCable follows each endpoint’s `usb_power_delivery` link first. It uses
the device path as a fallback when a single port can be identified.
Unmatched or conflicting records appear under advanced sources.

In JSON, use `port.power_delivery` for the full list of records with owner,
revision, version and source and sink capabilities. The older
`port.source_capabilities` field contains offers when a single record
advertises them. It stays empty when several records offer power.
Unassigned records have their own `power_delivery` entry in `advanced_devices`.

## Connection details

The [Type-C driver](https://github.com/torvalds/linux/blob/v7.3/drivers/usb/typec/class.c)
uses brackets for two different things. The highlighted port mode is
the default for the next negotiation. The highlighted partner mode is
active now. WhatCable shows negotiated USB speed alongside these modes
only when the USB device’s `typec` link identifies the partner.

The power mode can confirm USB Power Delivery even when the list of
offers is missing. Orientation, VCONN supply and separate Type-C and PD
revisions appear when available.

## Displays and docks

WhatCable matches a local alternate mode to the device by both its vendor
identifier (SVID) and mode number. A lower priority number means the port
prefers that mode. The active flag tells you whether it is in use.
Cable compatibility is assessed separately using cable identity and
plug modes. A missing match in an incomplete list leaves support unknown.

## Checking hardware

Compare the development app with its `--json --raw` report. With a charger,
check which endpoint offers power. With a dock, compare the active USB mode,
link speed and display mode before and after reconnecting. A system with
empty Type-C and PD classes cannot verify these paths. Automated tests
use temporary sysfs trees so they run on such systems too.
