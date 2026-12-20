from urllib.parse import urlparse

import httpx


def normalize_base_url(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Lumina URL must be a valid http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("Do not embed credentials in the Lumina URL")
    return base


async def fetch_floorplans(base_url: str) -> list[dict]:
    base = normalize_base_url(base_url)
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        response = await client.get(f"{base}/api/home-assistant/floorplans")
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
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
        with image_path.open("rb") as handle:
            response = await client.post(
                f"{base}/api/media/panos/upload",
                data=data,
                files={"file": ("panorama.jpg", handle, "image/jpeg")},
            )
        response.raise_for_status()
        payload = response.json()
    return {
        "ok": True,
        "url": payload.get("url"),
        "attached": bool(payload.get("attached")),
    }
