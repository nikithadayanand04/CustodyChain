"""Posts GPS pings for the item that is in transit (seeded case CEN-130/2026) to the
running web app, exactly as a vehicle's tracker would (X-API-Key header).

    python demos/gps_simulator.py [--seal-break] [--base http://localhost:5050] [--fast]

Open the item's page while it runs and press Replay on the transport map.
"""
import argparse
import datetime as dt
import json
import time

import requests

from _common import ROOT, bad, config, ok, step, title

ROUTE = [(12.9690, 77.5880), (12.9672, 77.5852), (12.9658, 77.5823), (12.9641, 77.5802), (12.9622, 77.5781),
         (12.9609, 77.5760), (12.9594, 77.5737)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:5050")
    ap.add_argument("--seal-break", action="store_true", help="report a broken seal from the 4th ping on")
    ap.add_argument("--fast", action="store_true", help="no pause between pings")
    args = ap.parse_args()
    out = ROOT / "seed_output" if not config.USER_SUFFIX else config.ANCHORS_PATH.parent / "seed_output"  # as seed.py
    info = json.loads((out / "vehicles.json").read_text())
    custody = info["in_transit"]["custody_id"]
    key = info["vehicles"][0]["api_key"]
    title(f"GPS simulator — vehicle {info['vehicles'][0]['reg_no']}, custody leg #{custody} "
          f"(item #{info['in_transit']['evidence_id']})")
    step("A ping with a wrong API key is refused")
    r = requests.post(f"{args.base}/api/transport", json={"custody_id": custody, "lat": 12.96, "lng": 77.58},
                      headers={"X-API-Key": "not-a-key"}, timeout=10)
    (ok if r.status_code == 401 else bad)(f"HTTP {r.status_code}: {r.json().get('error')}")
    step("Driving to the Central Malkhana")
    for i, (lat, lng) in enumerate(ROUTE):
        seal = not (args.seal_break and i >= 3)
        body = {"custody_id": custody, "lat": lat, "lng": lng, "seal_intact": seal,
                "t": dt.datetime.now(dt.timezone.utc).isoformat()}
        r = requests.post(f"{args.base}/api/transport", json=body, headers={"X-API-Key": key}, timeout=10)
        j = r.json()
        msg = f"ping {i + 1}: {lat:.4f},{lng:.4f} seal={'intact' if seal else 'BROKEN'} -> HTTP {r.status_code}"
        (ok if j.get("ok") else bad)(msg + ("" if j.get("ok") else f" {j.get('error')}"))
        if not j.get("ok") and r.status_code == 409:
            print("   (the leg is no longer open — re-run `make seed` to get a fresh in-transit item)")
            break
        if not args.fast:
            time.sleep(1)


if __name__ == "__main__":
    main()
