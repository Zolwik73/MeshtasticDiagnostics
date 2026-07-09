# Meshtastic diagnostics dashboard

A lightweight diagnostics dashboard for Meshtastic. The app keeps a single
serial connection to a node, decodes incoming packets, and stores data in
JSONL/JSON files. The web dashboard shows packet statistics, telemetry,
neighborinfo and traceroute responses, and builds a network topology view from
known nodes and links.

## Features

- web dashboard at `http://127.0.0.1:8765`
- telemetry, neighborinfo, and traceroute requests from one input
- text messages sent from console mode
- packet log stored in `logs/diag.jsonl`
- persistent topology state stored in `logs/network.json`
- network topology with nodes, arrows, SNR values, and neighbor details
- topology range filter: last hour, day, week, or all history
- console mode for use without a browser

## Screenshots

### Topology

![Topology](docs/topology.png)

### Dashboard

![Dashboard](docs/dashboard.png)

### Requests

![Requests](docs/requests.png)

## Installation

Requirements:

- Python 3.10 or newer
- a Meshtastic node connected over USB
- a Meshtastic node on a serial port. The tools auto-detect the port when
  possible; pass `--port COM27` if more than one likely device is connected.

Clone the repository and enter the project directory:

```powershell
git clone <repository-url>
cd <repository-directory>
```

Create a virtual environment:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
py -m pip install --upgrade pip
py -m pip install meshtastic pypubsub
```

If you do not know the serial port, you can list available ports in
PowerShell:

```powershell
[System.IO.Ports.SerialPort]::GetPortNames()
```

## Web Dashboard

The simplest way to start the web dashboard:

```powershell
.\run_web.bat
```

The dashboard is available at:

```text
http://127.0.0.1:8765
```

You can also pass options manually:

```powershell
py diag_web.py --port COM27 --http-port 8765
```

When `--port` is omitted, the app tries to auto-detect the Meshtastic serial
port.

Use a custom topology state file:

```powershell
py diag_web.py --port COM27 --network-log logs/my-network.json
```

## Console Mode

```powershell
.\run_diag.bat
```

Or run it manually:

```powershell
py diag_app.py --port COM27
```

Or omit `--port` to use auto-detection:

```powershell
py diag_app.py
```

## Commands

In the web dashboard, enter a node ID in the `Node ID` field and choose an
action:

- `Telemetry` - request telemetry/device metrics
- `Neighbor` - request neighborinfo
- `Traceroute` - request a route to the node

In console mode, type commands at the bottom of the screen:

```text
t NODE       telemetry/device metrics request
n NODE       neighbor info request
r NODE       traceroute request
m TEXT       send a text message on the default channel
clear        clear the recent packet list on screen
q            quit
```

`NODE` can be entered as `cd78121c`, `!cd78121c`, or `0xcd78121c`.

Examples:

```text
t cd78121c
n !f669cba4
r 883e7b5c
m Hello from diagnostics
```

## Logs And Topology

Default packet log:

```text
logs/diag.jsonl
```

JSONL stores one packet per line. It works well for long-running diagnostics
because new records can be safely appended while the program is running.

Persistent topology state:

```text
logs/network.json
```

This file contains known nodes, telemetry, and links discovered from
neighborinfo and traceroute packets, so the network view is available after a
restart. If the topology file does not exist, the app tries to rebuild it from
`logs/diag.jsonl`.

Log all packets, not only diagnostic packets:

```powershell
py diag_app.py --port COM27 --log-all
```

## Notes

The dashboard does not automatically poll every known node. The topology is
updated from packets received from the mesh and from responses to your
neighborinfo/traceroute requests.
