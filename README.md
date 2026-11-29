# PetLibro Uni (`petlibro-uni`)

Unified self-hosted web interface and schedule manager for households running both generations of PetLibro smart feeders:

1. **PetLibro Lite (`PLAF103` Granary Smart Feeder)** — authenticates against Tuya's whitelabel cloud (`a1.tuyaus.com`) once to obtain your feeder's `localKey`, then controls schedules (`DP 231`), manual portion feeds (`DP 232`), master power (`DP 101`), and live telemetry directly over your **home LAN** (`tinytuya`, Tuya protocol 3.4).
2. **PetLibro (`PLAF109` Polar Wet Food Feeder)** — authenticates against PetLibro's cloud REST API (`api.us.petlibro.com`) to read and reposition refrigerated plate windows (`wetListV3` / `reposition`), monitor chamber temperature and active plate position (`1–3`), open/close the feeding lid (`manualFeedNow` / `stopFeedNow`), and rotate the bowl carousel.

## Architecture

- **Parent Household Profile**: A central profile (with IANA timezone) linking one or both PetLibro accounts (`petlibro_lite` + `petlibro_new`).
- **Native Schedule Sync**: Meals created, edited, toggled, deleted, or reassigned between feeders in the central UI are validated for the target feeder's capabilities (dry weekday portions vs. wet refrigerated plate time windows) and pushed directly to the feeder's native schedule storage so meals still run on-device if your server restarts.
- **Encrypted Local Persistence**: Passwords, cloud session tokens, and Tuya `localKey` values are encrypted at rest in SQLite using Fernet (`cryptography`), keyed by `PETLIBRO_SECRET_KEY` or an auto-generated `backend/data/.secret_key`.

## Quick Start

> **Network requirement:** Run the backend on a machine on the same LAN/VLAN as your `PLAF103` so TCP port `6668` (and optional UDP discovery ports `6666`/`6667`) can reach the feeder.

### 1. Backend Setup (Python 3.12+)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 2. Frontend Setup (Node.js 20+)

For development (with hot reload proxying `/api` to `127.0.0.1:8000`):

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

For single-port production serving directly from FastAPI (`http://localhost:8000`):

```powershell
cd frontend
npm run build
cd ..\backend
.\.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Setup & Troubleshooting Notes

### PetLibro (New) Single-Session Rule (`PLAF109`)
The newer PetLibro mobile app only allows **one active login session per account**. Signing in with your primary account here will sign out your phone (and vice versa).
- **Recommended setup:** Create a second PetLibro account for `petlibro-uni` and share your `PLAF109` to that secondary account via **Device Sharing** in the PetLibro mobile app.

### PetLibro Lite LAN Discovery & `PLAF103` DP Inspector
- **Automatic LAN Scan vs. Manual IP:** When linking your PetLibro Lite account, the backend scans your LAN via UDP broadcast and matches discovered Tuya `devId`s against your cloud account (`tuya.m.device.get`) to pull the `localKey`. If your router blocks UDP broadcast or you run across subnets/Docker/WSL2, supply your feeder's static DHCP IP in the **Optional Feeder LAN IP** field (or edit the IP later via the gear icon on the feeder card).
- **Verifying `PLAF103` Data Points:** Click the **CPU icon** on the `PLAF103` feeder card to open the **Raw DP Inspector**. It displays the live Tuya Data Points reported by your feeder alongside editable DP ID mappings (`schedules: 231`, `feed_portions: 232`, `master_switch: 101`, `food_level: 241`, etc.) in case your `PLAF103` firmware revision uses a different DP number.

## Running Tests

```powershell
cd backend
.\.venv\Scripts\pytest -v
```

## Credits & Upstream References

- [louis-thiery/ha-petlibro-lite](https://github.com/louis-thiery/ha-petlibro-lite) — Tuya-whitelabel cloud authentication, LAN `tinytuya` transport patterns, and `DP 231` 5-byte schedule format.
- [jjjonesjr33/petlibro](https://github.com/jjjonesjr33/petlibro) — PetLibro cloud REST endpoints and `PLAF109` Polar wet food feeder API reference.
