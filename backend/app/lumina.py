import ipaddress
import os
import socket
from urllib.parse import urlparse

import httpx


def configured_lumina_hosts() -> set[str]:
    return {
        host.strip().lower().rstrip(".")
        for host in os.environ.get("PANOFORGE_LUMINA_HOSTS", "").split(",")
        if host.strip()
    }


def local_network_host(hostname: str) -> bool:
    host = hostname.lower().rstrip(".")
    if host in configured_lumina_hosts():
        return True
    try:
        records = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve Lumina host '{hostname}'") from exc
    addresses = {record[4][0] for record in records}
    if not addresses:
        raise ValueError(f"Could not resolve Lumina host '{hostname}'")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not (ip.is_loopback or ip.is_private or ip.is_link_local):
            return False
    return True


def normalize_base_url(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Lumina URL must be a valid http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("Do not embed credentials in the Lumina URL")
    if not parsed.hostname or not local_network_host(parsed.hostname):
        raise ValueError(
            "Lumina host must resolve to a loopback/private LAN address, "
            "or be named in PANOFORGE_LUMINA_HOSTS"
        )
    return base


def reject_redirect(response: httpx.Response) -> None:
    if response.is_redirect:
        raise ValueError("Lumina redirects are not followed; enter the final Lumina URL")


async def fetch_floorplans(base_url: str) -> list[dict]:
    base = normalize_base_url(base_url)
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        response = await client.get(f"{base}/api/home-assistant/floorplans")
        reject_redirect(response)
        response.raise_for_status()
        data = response.json()
    if not isinstance(data, list):
        raise ValueError("Lumina returned an unexpected floorplan response")
    return data


async def upload_pano(base_url: str, image_path, floorplan_id: str | None, room_id: str | None) -> dict:
    base = normalize_base_url(base_url)
    data = {}
    if floorplan_id:
        data["floorplan_id"] = floorplan_id
    if room_id:
        data["room_id"] = room_id
    async with httpx.AsyncClient(timeout=120, follow_redirects=False) as client:
        with image_path.open("rb") as handle:
            response = await client.post(
                f"{base}/api/media/panos/upload",
                data=data,
                files={"file": ("panorama.jpg", handle, "image/jpeg")},
            )
        reject_redirect(response)
        response.raise_for_status()
        payload = response.json()
    return {
        "ok": True,
        "url": payload.get("url"),
        "attached": bool(payload.get("attached")),
    }
