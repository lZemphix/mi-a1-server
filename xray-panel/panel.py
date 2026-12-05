"""Логика xray-панели: подписка (Happ-UA), гео, выбор сервера, пинг."""
import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

BASE = Path(os.environ.get("XRAY_BASE", "/opt/xray"))
CONFIG = BASE / "config.json"
SUB_CACHE = BASE / "sub.json"
SUB_URL = os.environ.get("XRAY_SUB_URL", "https://cdn.goldbanned.dev:2096/sub/948505838")
HAPP_UA = os.environ.get("XRAY_UA", "Happ/4.8.0/Android/13")
XRAY_BIN = os.environ.get("XRAY_BIN", str(BASE / "xray"))
GEO_FILES = {
    "geosite.dat": "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download/geosite.dat",
    "geoip.dat": "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download/geoip.dat",
}

STATE = {
    "servers": [], "configs": [], "selected": None, "sub_hash": None,
    "sub_updated": None, "geo_updated": None, "last_ping": None, "mode": "proxy",
}


def _http_get(url, ua=None, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": ua} if ua else {})
    return urllib.request.urlopen(req, timeout=timeout).read()


def fetch_subscription():
    return json.loads(_http_get(SUB_URL, HAPP_UA, 30))


def parse_servers(configs):
    out = []
    for i, c in enumerate(configs):
        addr = ""
        for o in c.get("outbounds", []):
            if o.get("protocol") == "vless":
                v = o["settings"]["vnext"][0]
                addr = f"{v['address']}:{v['port']}"
                break
        out.append({"index": i, "remarks": c.get("remarks") or f"Сервер {i+1}", "address": addr})
    return out


def refresh_subscription():
    try:
        configs = fetch_subscription()
    except Exception as e:
        return {"ok": False, "error": str(e)}
    h = hashlib.sha256(json.dumps(configs, sort_keys=True).encode()).hexdigest()[:12]
    changed = h != STATE["sub_hash"]
    STATE.update(sub_hash=h, configs=configs, servers=parse_servers(configs), sub_updated=time.time())
    try:
        SUB_CACHE.write_text(json.dumps(configs))
    except Exception:
        pass
    return {"ok": True, "changed": changed, "count": len(configs)}


def download_geos():
    BASE.mkdir(parents=True, exist_ok=True)
    done = []
    for name, url in GEO_FILES.items():
        try:
            (BASE / name).write_bytes(_http_get(url, timeout=180))
            done.append(name)
        except Exception:
            pass
    if done:
        STATE["geo_updated"] = time.time()
    return done


def _active(unit):
    r = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True)
    return r.stdout.strip() == "active"


def _port_open(port=10809):
    import socket
    s = socket.socket()
    s.settimeout(0.3)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def restart_xray():
    subprocess.run(["systemctl", "restart", "xray-core"], check=False)
    for _ in range(16):
        time.sleep(0.5)
        if _active("xray-core") and _port_open():
            return


def _xray_env():
    return {**os.environ, "XRAY_LOCATION_ASSET": str(BASE)}


def _sanitize_and_test(cfg):
    """Вырезает нерезолвящиеся geosite:/geoip: категории, пока xray -test не пройдёт."""
    for _ in range(60):
        CONFIG.write_text(json.dumps(cfg, ensure_ascii=False))
        r = subprocess.run(
            [XRAY_BIN, "run", "-test", "-c", str(CONFIG)],
            capture_output=True, text=True, timeout=30, env=_xray_env(),
        )
        if r.returncode == 0:
            return True, ""
        err = (r.stderr or "") + (r.stdout or "")
        m = re.search(r"illegal (?:domain|ip) rule: (geosite|geoip):([^ >]+)", err)
        if m:
            kind, val = m.group(1), m.group(2)
            token = f"{kind}:{val}"
            removed = False
            for rule in cfg.get("routing", {}).get("rules", []):
                for key in ("domain", "ip"):
                    if key in rule:
                        new = [x for x in rule[key] if x.lower() != token.lower()]
                        if len(new) != len(rule[key]):
                            removed = True
                        rule[key] = new
            if not removed:
                return False, err.strip().splitlines()[-1]
            continue
        if "no effective fields" in err:
            rules = cfg.get("routing", {}).get("rules", [])
            for i, rule in enumerate(rules):
                if not (set(rule) - {"type", "outboundTag", "balancerTag"}):
                    del rules[i]
                    break
            else:
                return False, err.strip().splitlines()[-1]
            continue
        return False, err.strip().splitlines()[-1] if err.strip() else "config error"
    return False, "слишком много правок"


def select_server(index):
    configs = STATE.get("configs") or json.loads(SUB_CACHE.read_text())
    if not isinstance(index, int) or index < 0 or index >= len(configs):
        return {"ok": False, "error": "нет сервера"}
    cfg = json.loads(json.dumps(configs[index]))
    if STATE.get("mode", "proxy") == "proxy":
        cfg["routing"] = {"rules": [{"type": "field", "network": "tcp,udp", "outboundTag": "proxy"}]}
    ok, err = _sanitize_and_test(cfg)
    if not ok:
        return {"ok": False, "error": err}
    STATE["selected"] = index
    restart_xray()
    return {"ok": True, "selected": index, "remarks": STATE["servers"][index]["remarks"] if index < len(STATE["servers"]) else ""}


def set_mode(mode):
    if mode not in ("proxy", "geo"):
        return {"ok": False, "error": "режим: proxy|geo"}
    STATE["mode"] = mode
    if STATE["selected"] is not None:
        select_server(STATE["selected"])
    return {"ok": True, "mode": mode}


def start_xray():
    subprocess.run(["systemctl", "start", "xray-core"], check=False)
    time.sleep(1)
    return {"ok": _active("xray-core")}


def stop_xray():
    subprocess.run(["systemctl", "stop", "xray-core"], check=False)
    return {"ok": True}


def ping(index=None, target="https://www.youtube.com/generate_204"):
    if isinstance(index, int) and index != STATE["selected"]:
        select_server(index)
    last = {"ok": False, "code": "000", "ms": 0}
    for attempt in range(3):
        try:
            r = subprocess.run(
                ["curl", "-s", "-o", "/dev/null", "-x", "http://127.0.0.1:10809",
                 "-m", "12", "-w", "%{http_code} %{time_total}", target],
                capture_output=True, text=True, timeout=20,
            )
            parts = r.stdout.split()
            code = parts[0] if parts else "000"
            tt = float(parts[1]) if len(parts) > 1 else 0.0
            last = {"ok": code not in ("000", ""), "code": code, "ms": int(tt * 1000)}
            STATE["last_ping"] = {**last, "target": target}
            if last["ok"]:
                return last
        except Exception as e:
            last = {"ok": False, "error": str(e)}
        time.sleep(1)
    return last


def status():
    return {
        "xray_active": _active("xray-core"),
        "selected": STATE["selected"],
        "servers": STATE["servers"],
        "sub_updated": STATE["sub_updated"],
        "geo_updated": STATE["geo_updated"],
        "last_ping": STATE["last_ping"],
        "mode": STATE.get("mode", "proxy"),
    }


def auto_update_loop():
    while True:
        try:
            refresh_subscription()
            download_geos()
        except Exception:
            pass
        time.sleep(3600)


def start_auto():
    threading.Thread(target=auto_update_loop, daemon=True).start()


def bootstrap():
    BASE.mkdir(parents=True, exist_ok=True)
    if SUB_CACHE.exists():
        try:
            STATE["configs"] = json.loads(SUB_CACHE.read_text())
            STATE["servers"] = parse_servers(STATE["configs"])
        except Exception:
            pass
    if not STATE["configs"]:
        refresh_subscription()
    if not (BASE / "geosite.dat").exists():
        download_geos()
    start_auto()