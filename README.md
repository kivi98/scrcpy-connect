# scrcpy-connect

A small, no-fuss **Linux desktop GUI** to connect and disconnect an Android
device via [scrcpy](https://github.com/Genymobile/scrcpy) with a single click —
including from the system tray.

It was built for a real problem: using a phone with a **broken display** as a
wired test device. With one click it launches:

```
scrcpy --keyboard=uhid --mouse=uhid [--video-bit-rate=…] [--max-size=…] [--no-audio] …
```

`--keyboard=uhid --mouse=uhid` gives a physical-style HID keyboard and mouse
**together with** video and audio in a single process — no second terminal
needed. (A two-process `video + --otg` mode is also available if you prefer it.)

![scrcpy-connect](docs/screenshot.png)

## Features

- **One-click Connect / Disconnect** from the window or the system tray.
- **Live device detection** — plug/unplug updates the UI within ~1.5 s; a device
  picker appears automatically when more than one device is attached.
- **Two input modes** (in Settings):
  - *Single process — uhid* (default): video + audio + HID input in one process.
  - *Two processes — video + otg*: plain `scrcpy` plus a separate `scrcpy --otg`.
    They start and stop together; if one exits unexpectedly the other is torn down.
- **System tray** icon with Connect/Disconnect/Show/Quit.
- **Live log** panel of scrcpy output for troubleshooting (collapsible).
- **Editable settings** (bitrate, max size, audio, extra scrcpy flags) saved to
  `~/.config/scrcpy-connect/config.json`.
- Detects scrcpy crashes / non-zero exits and reflects them in the UI.
- **Wireless connection** (new in 2.0) — connect over Wi-Fi straight from the
  app via the **Wireless…** button, no terminal needed:
  - *USB → Wi-Fi* — one click enables `adb tcpip`, reads the phone's IP and
    connects, so you can unplug the cable.
  - *Pair* — Android 11+ pairing-code flow (Wireless debugging).
  - *Discover* — auto-find devices advertising Wireless debugging over mDNS.
  - *Remembered devices* — reconnect (or auto-reconnect on startup) and forget.

## Requirements

- Linux (X11 or Wayland).
- [`scrcpy`](https://github.com/Genymobile/scrcpy) **2.4+** (uhid input; 3.1+ for
  full HID mouse) and `adb`, both on your `PATH`.
- Python **3.10+**.

Install the external tools with your package manager:

```bash
# Fedora
sudo dnf install scrcpy android-tools
# Debian / Ubuntu
sudo apt install scrcpy adb
# Arch
sudo pacman -S scrcpy android-tools
```

## Install

The recommended way is [pipx](https://pipx.pypa.io) (isolated, no venv juggling):

```bash
pipx install git+https://github.com/kivi98/scrcpy-connect.git
```

Or from a local checkout:

```bash
git clone https://github.com/kivi98/scrcpy-connect.git
cd scrcpy-connect
pipx install .          # or: pip install --user .
```

Then add a desktop launcher (shows up in your app grid; resolves its own paths):

```bash
scrcpy-connect --install-desktop
```

## Usage

```bash
scrcpy-connect              # launch the GUI
scrcpy-connect --version
scrcpy-connect --install-desktop      # add the app-menu launcher + icon
scrcpy-connect --uninstall-desktop    # remove them
```

Plug in your phone (enable **USB debugging** and accept the prompt), then click
**Connect**. To autostart on login, copy the installed entry into autostart:

```bash
cp ~/.local/share/applications/scrcpy-connect.desktop ~/.config/autostart/
```

### Connect wirelessly

Click **Wireless…** to open the wireless dialog. Pick whichever flow suits you:

- **USB → Wi-Fi** — the simplest path. Plug the phone in over USB once, pick it,
  choose a port (default `5555`) and hit **Enable & Connect**. The app enables
  TCP/IP mode, finds the phone's Wi-Fi IP and connects — then you can unplug.
- **Pair** — for Android 11+ without a cable. On the phone open *Developer
  options → Wireless debugging → Pair device with pairing code* and type the IP,
  pairing port and 6-digit code into the dialog.
- **Discover** — with *Wireless debugging* enabled, hit **Refresh** to list
  devices found over mDNS and pair/connect with one click.

Connected wireless devices are remembered for one-click **Reconnect** (and
optional auto-reconnect on startup, in Settings). Once connected, a 📶 device
appears in the main picker exactly like a USB one — click **Connect** to mirror.

> Wireless adb needs the phone and computer on the same network; some Wi-Fi
> networks block the required ports. mDNS discovery requires adb's mDNS support.

## Run from source (development)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e .
python -m scrcpy_gui
```

## Troubleshooting

- **No tray icon on GNOME.** GNOME removed the legacy tray; install the
  *AppIndicator and KStatusNotifierItem Support* extension. The window works
  fully without it.
- **`scrcpy`/`adb` not found.** Install them (see Requirements). Paths can also be
  overridden via `scrcpy_path` / `adb_path` in the config file.
- **Device shows `unauthorized`.** Unlock the phone and accept the USB-debugging
  prompt; if there's no display, the authorization persists once accepted on a
  trusted host.
- **uhid keyboard layout.** scrcpy may prompt the device for a hardware keyboard
  layout the first time; this is normal.

## How it works

| Module | Responsibility |
| --- | --- |
| `config.py` | Settings persistence and scrcpy command construction. |
| `device_monitor.py` | Non-blocking `adb devices` polling; emits change signals. |
| `process_manager.py` | scrcpy process lifecycle (single or dual), crash detection. |
| `main_window.py` | The window, tray, and signal wiring. |
| `desktop.py` | Runtime install/uninstall of the `.desktop` launcher. |
| `cli.py` | Argument parsing and GUI bootstrap. |

## Contributing

Issues and pull requests are welcome. Keep changes focused and match the existing
style. There are no heavy build steps — clone, `pip install -e .`, and run.

## Disclaimer

scrcpy-connect is an independent wrapper and is **not affiliated with or endorsed
by Genymobile or the scrcpy project**. "scrcpy" is the name of that separate
project, used here only to describe what this tool drives.

## License

[MIT](LICENSE) © kivi98. scrcpy itself is a separate project by Genymobile,
licensed under Apache-2.0.
