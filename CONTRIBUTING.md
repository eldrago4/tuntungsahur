# Contributing

## Report a bug

Open an [issue](https://github.com/eldrago4/tuntungsahur/issues/new/choose) and include:

- App version (right-click the dots: the top line, or `flight-overlay --version`)
- Your system (Windows 11, Ubuntu 24.04, …) and how you installed it
- Infinite Flight version and device
- What happened, and what you expected
- A screenshot if it is a display problem

Optional, but very helpful: the state list Infinite Flight sent. Right-click the dots ›
**Open last state manifest**, then attach the file.

## Suggest a feature

Open an issue with the **Feature request** form. Say what you want to see and why.

## Send code

1. Fork, then make a branch: `git checkout -b fix-short-name`
2. Run it: `python3 -m flight_overlay` (use `python3 tools/mock_if.py` if you have no phone nearby)
3. Check it: `python3 -m flight_overlay --selftest /tmp/bar.png` must exit 0
4. Keep changes small and focused. Match the existing style.
5. Open a pull request. Say what changed and how you tested it.

## Code map

| File | What it does |
|---|---|
| `flight_overlay/connect.py` | Finds the device and talks to the Connect API |
| `flight_overlay/flight.py` | Turns raw states into phase, progress, ETA, … |
| `flight_overlay/ui.py` | Draws the bar |
| `flight_overlay/osint.py` | OS bits: start at login, notifications, click-through |
| `flight_overlay/app.py` | App start, tray, background mode |
| `packaging/` | Build files for each package type |

## Make a release

Bump `__version__` in `flight_overlay/__init__.py`, the spec, PKGBUILD and metainfo,
then push a tag like `v1.0.1`. GitHub Actions builds everything and uploads it to Releases.
