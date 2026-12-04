import argparse
import json
import os
import socket
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


DISKS = (
    ("/", "Система"),
    ("/run/media/greetd/sdcard", "SD-карта"),
)
DOCKER = ("/usr/bin/docker", "--host", "unix:///var/run/docker.sock")
HISTORY_PATH = Path("/var/lib/device-status/history.json")
HISTORY_LIMIT = 120


def cpu_ticks():
    try:
        with open("/proc/stat", encoding="ascii") as stats:
            name, *values = stats.readline().split()
        if name == "cpu" and len(values) >= 8:
            return tuple(map(int, values[:8]))
    except (OSError, ValueError):
        pass
    return None


def cpu_percent(before, after):
    if before is None or after is None:
        return None
    changes = [end - start for start, end in zip(before, after, strict=True)]
    # Linux may correct iowait downward. The other counters must advance monotonically.
    changes[4] = max(0, changes[4])
    if any(change < 0 for change in changes):
        return None
    total = sum(changes)
    idle = changes[3] + changes[4]
    return round(100 * (total - idle) / total, 1) if total else None


def cpu_status():
    before = cpu_ticks()
    if before is None:
        return {"percent": None}
    time.sleep(1)
    return {"percent": cpu_percent(before, cpu_ticks())}


def power_attribute(device, name):
    try:
        return (device / name).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None


def power_integer(device, name):
    try:
        return int(power_attribute(device, name))
    except (TypeError, ValueError):
        return None


def battery_status(power_supplies=Path("/sys/class/power_supply")):
    for device in sorted(power_supplies.glob("*")):
        if power_attribute(device, "type") != "Battery" or power_attribute(device, "present") == "0":
            continue
        if power_attribute(device, "scope") == "Device":
            continue
        capacity = power_integer(device, "capacity")
        temperature = power_integer(device, "temp")
        return {
            "percent": capacity if capacity is not None and 0 <= capacity <= 100 else None,
            "temperature_c": temperature / 10 if temperature is not None else None,
            "status": power_attribute(device, "status"),
        }
    return None


def uptime_seconds():
    try:
        with open("/proc/uptime", encoding="ascii") as uptime:
            return float(uptime.read().split()[0])
    except (OSError, ValueError):
        return None


def memory_status():
    fields = {}
    with open("/proc/meminfo", encoding="ascii") as meminfo:
        for line in meminfo:
            name, value = line.split(":", 1)
            fields[name] = int(value.split()[0]) * 1024

    cache = fields["Buffers"] + fields["Cached"] + fields["SReclaimable"]
    total = fields["MemTotal"]
    free = fields["MemFree"]
    swap_total = fields["SwapTotal"]
    swap_free = fields["SwapFree"]

    with open("/proc/swaps", encoding="ascii") as swaps:
        next(swaps, None)
        devices = [
            {"path": path, "total": int(size) * 1024, "used": int(used) * 1024}
            for path, _kind, size, used, _priority in (line.split() for line in swaps)
        ]

    return {
        "memory": {
            "total": total,
            "used": max(0, total - free - cache),
            "free": free,
            "available": fields["MemAvailable"],
            "cache": cache,
        },
        "swap": {
            "total": swap_total,
            "used": swap_total - swap_free,
            "free": swap_free,
            "devices": devices,
        },
    }


def disk_status():
    mounts = {}
    with open("/proc/self/mountinfo", encoding="ascii") as mountinfo:
        for line in mountinfo:
            mount, filesystem = line.split(" - ", 1)
            mounts[mount.split()[4]] = filesystem.split()[1]

    result = []
    for path, label in DISKS:
        disk = {"path": path, "label": label}
        result.append(disk)
        if path not in mounts:
            disk["error"] = "Раздел не смонтирован"
            continue
        try:
            stats = os.statvfs(path)
        except OSError:
            disk["error"] = "Не удалось получить данные"
            continue
        block_size = stats.f_frsize
        used = (stats.f_blocks - stats.f_bfree) * block_size
        available = max(0, stats.f_bavail) * block_size
        disk.update(
            source=mounts[path],
            total=stats.f_blocks * block_size,
            used=used,
            available=available,
            reserved=max(0, stats.f_bfree * block_size - available),
        )
    return result


def docker_rows(*args, timeout):
    result = subprocess.run(
        [*DOCKER, *args, "--format", "{{json .}}"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]


def docker_status():
    try:
        running = docker_rows("ps", timeout=4)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"error": "Docker недоступен", "containers": []}

    containers = [
        {"name": row["Names"], "image": row["Image"], "status": row["Status"]}
        for row in running
    ]
    result = {"containers": containers}
    if not containers:
        return result

    try:
        readings = docker_rows("stats", "--no-stream", timeout=7)
    except (OSError, ValueError, subprocess.SubprocessError):
        result["stats_error"] = "Не удалось получить расход ОЗУ контейнеров"
        return result

    memory = {row["Name"]: row["MemUsage"] for row in readings}
    for container in containers:
        usage = memory.get(container["name"])
        if usage:
            container["memory"] = usage.partition("/")[0].strip()
    return result


def write_snapshot(path, payload):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as snapshot:
        temporary = Path(snapshot.name)
        try:
            json.dump(payload, snapshot, ensure_ascii=False)
            snapshot.close()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load_history():
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_history(history):
    try:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=HISTORY_PATH.parent, delete=False
        ) as snapshot:
            temporary = Path(snapshot.name)
            json.dump(history, snapshot, ensure_ascii=False)
            snapshot.close()
            temporary.chmod(0o644)
            temporary.replace(HISTORY_PATH)
    except OSError:
        pass
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def history_point(payload):
    memory = payload["memory"]
    swap = payload["swap"]
    battery = payload["battery"]
    return {
        "t": int(time.time()),
        "cpu": payload["cpu"]["percent"],
        "mem": round(100 * memory["used"] / memory["total"], 1) if memory["total"] else None,
        "swap": round(100 * swap["used"] / swap["total"], 1) if swap["total"] else None,
        "bat": battery["percent"] if battery else None,
    }


def main():
    parser = argparse.ArgumentParser(description="Собрать метрики сервера в JSON")
    parser.add_argument("--output", type=Path, default=Path("/run/device-status/status.json"))
    args = parser.parse_args()

    payload = {
        "hostname": socket.gethostname(),
        **memory_status(),
        "disks": disk_status(),
        "docker": docker_status(),
        "cpu": cpu_status(),
        "battery": battery_status(),
        "uptime": uptime_seconds(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    history = load_history()
    history.append(history_point(payload))
    history = history[-HISTORY_LIMIT:]
    save_history(history)
    payload["history"] = history
    write_snapshot(args.output, payload)


if __name__ == "__main__":
    main()
