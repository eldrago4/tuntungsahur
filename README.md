# Flight Overlay

A small always-on-top bar that shows your [Infinite Flight](https://infiniteflight.com) flight on your computer.
Infinite Flight runs on your phone or tablet. The bar finds it on your Wi-Fi by itself.

![Flight Overlay](docs/screenshot.png)

## What it shows

- Flight phase, route, progress, distance left, ETE and ETA
- Altitude, vertical speed, ground speed, airspeed, heading and Mach
- Autopilot (AP, AP+), gear, flaps and spoilers
- COM1 station and frequency. The **ATC** badge pulses when ATC waits for your reply
- The bar turns **amber** on a warning: overspeed, stall, master warning and other active warnings

![States](docs/states.png)

## Download

Get the file for your system from [Releases](https://github.com/eldrago4/tuntungsahur/releases/latest).

| System | File | How to install |
|---|---|---|
| Windows 10/11 | `FlightOverlay-Setup-x64.exe` | Run it. Or use the portable `.zip` |
| macOS (Apple silicon) | `FlightOverlay-macOS-arm64.dmg` | Drag to Applications. First start: right-click › Open |
| Any Linux | `FlightOverlay-x86_64.AppImage` | `chmod +x` it, then run it. It adds itself to your apps menu |
| Debian, Ubuntu, Mint, elementary | `flight-overlay_*_all.deb` | `sudo apt install ./flight-overlay_*_all.deb` |
| Fedora | `flight-overlay-*.noarch.rpm` | `sudo dnf install ./flight-overlay-*.noarch.rpm` |
| Flatpak | `FlightOverlay.flatpak` | `flatpak install --user FlightOverlay.flatpak` |
| Arch (AUR) | `flight-overlay` | `yay -S flight-overlay` |

## Use

1. In Infinite Flight: **Settings › General › Infinite Flight Connect** on.
2. Phone and computer on the same Wi-Fi. No VPN, no guest Wi-Fi.
3. Start **Flight Overlay** from your apps menu (Windows: Start menu, macOS: Applications). The bar appears and connects.

- **Move:** drag the dots on the left edge. Double-click them to snap to the top.
- **Menu:** right-click the dots (opacity, position, click-through, notifications, start at login, quit).
- Clicks go through the bar to the window below. It fades when the pointer is over it.

### Start at login

Turn on **Start at login** in the menu or tray (the Windows installer offers it too). Flight Overlay then waits in the background and
shows the bar when Infinite Flight is found. The bar hides about 20 s after the flight ends.
To show it by hand, start Flight Overlay again from your apps menu.

### Notifications

You get a notification when Infinite Flight connects, when ATC waits for your reply, when a warning
comes on, and when you arrive. Turn them off in the menu.

### Not finding your device?

- Check Infinite Flight Connect is on and you are in a flight or the main menu.
- Right-click the dots › **Connect to device IP…** and type the phone's IP.
- Allow the app in your firewall (TCP 10112, UDP 15000).

## Run from source

Needs Python 3.8+, GTK 3, PyGObject and pycairo.

```sh
# Debian/Ubuntu
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0
git clone https://github.com/eldrago4/tuntungsahur && cd tuntungsahur
python3 -m flight_overlay
```

Test without a phone: `python3 tools/mock_if.py` in one terminal, then start the app.

Linux note: the app runs on X11 (on Wayland it uses XWayland). Tray icons need a panel with
AppIndicator or XEmbed support.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

- Airport data: [OurAirports](https://ourairports.com/data/) (public domain) and InfiniteView (MIT)
- Font on Windows/macOS builds: [Inter](https://rsms.me/inter/) (SIL OFL 1.1)

Flight Overlay is not made by or affiliated with Infinite Flight LLC.

## License

[GPL-3.0](LICENSE)
