# WhatCable

Why does your SSD slow down when you swap USB-C cables? Can your charger
offer enough power for your laptop? WhatCable is a GNOME app that shows
what Linux knows about your ports, cables and connected devices.

![WhatCable showing connected USB devices and hardware details](data/screenshots/com.nedrichards.WhatCable.png)

## Try a cable swap

Plug in a drive or dock, open WhatCable and select the device. Check its
connection speed. Now keep the same port and device, swap just the cable
and press **F5** or **Ctrl+R** to refresh.

A change in speed is a useful clue. The speed you see describes the link
the devices agreed on. A 10 Gbit/s drive can still connect at 10 Gbit/s
through a 40 Gbit/s cable. To learn more about the cable itself, look for
its electronic identity, if Linux can read it.

## What do the results mean?

- **Charging** — A charger offering 20 V at 3 A can supply up to 60 W at
  that setting. Your laptop may draw much less. On supported Framework
  laptops, WhatCable can also show voltage and current reported by the
  embedded controller.
- **Displays and docks** — WhatCable compares the modes your device
  advertises with what it knows about the cable. An “unknown” result means
  there isn’t enough information to judge compatibility. Even a compatible
  cable needs a port that supports the mode.
- **Missing ports** — Linux can recognise a USB device while the laptop’s
  firmware handles charging and keeps the cable details to itself. If you
  see your device but no USB-C ports, you can still compare USB speeds.
  On some laptops the controller details also show whether Linux registered
  any ports.

WhatCable only reads hardware information. It won’t change charging settings
or switch USB modes. You can run it as a regular user. The Flatpak requests
broad device access so it can see hardware such as the Framework controller.
Host permissions still apply. If the app can’t read `/dev/cros_ec`, the
other checks still work.

## Run from source

Open this repository in GNOME Builder, select
`build-aux/com.nedrichards.WhatCable.Devel.json` and press **Run**.
The development edition uses GNOME 51 and can coexist with the stable app.

## Save a report

With the development Flatpak installed, run this once for each setup with
a different filename. You can then compare the two reports.

```sh
flatpak run com.nedrichards.WhatCable.Devel --json > cable-a.json
```

Add `--raw` for the underlying Linux values or `--usb4-debug` for USB4
counters when accessible. The Flatpak may be unable to read those counters.
Check reports for serial numbers and other identifying details before sharing.

## Further reading

- [Framework laptop investigation](docs/framework-13-usb-c-investigation.md)
- [How WhatCable reads Linux hardware data](docs/linux-support.md)
- [Maintenance](docs/maintenance.md) and [continuous integration](docs/CI.md)

Inspired by [Darryl Morley’s WhatCable](https://github.com/darrylmorley/whatcable).
Released under the [GNU GPL v3.0 or later](COPYING).

*Co-authored with a bunch of different AIs*
