# ShipPaulJobs Asset Inventory

A small, read-only script that builds an asset list of **your own computer** and the devices it already knows on the same network. Run it yourself; the report (HTML + CSV) stays on your computer. Nothing is sent anywhere.

More: https://www.shippauljobs.com/p/visitor-intel.html#spj-inventory

| File | For | Run |
|---|---|---|
| `SPJ-Asset-Inventory-mac.zip` | macOS | unzip, double-click `SPJ Asset Inventory.command` (first time: System Settings > Privacy & Security > Open Anyway) |
| `SPJ-Asset-Inventory.cmd` | Windows 10/11 | double-click (first time: More info > Run anyway) |
| `spj-inventory.sh` | macOS, Linux | `bash spj-inventory.sh` |
| `spj-inventory.ps1` | Windows 10/11 (PowerShell 5.1+) | `powershell -ExecutionPolicy Bypass -File .\spj-inventory.ps1` |

Options: `--sweep` / `-Sweep` pings the local /24 first to find quiet devices (use only on networks you own or manage; on company and ship networks ask IT first). `--out DIR` / `-Out DIR` sets the report folder (default: Desktop). `--no-open` / `-NoOpen` skips opening the report.

**What it reads:** OS and version, model, CPU, memory, disk, security settings (disk encryption, firewall, antivirus, remote access), network adapters, gateway and DNS, the neighbour (ARP) table, installed software.
**What it never does:** port scans, logins to other devices, changes to settings, uploads.

Keep the report private: it lists addresses and software that would help an attacker plan.
