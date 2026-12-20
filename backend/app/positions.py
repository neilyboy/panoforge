import re
from pathlib import Path

from .models import StitchStrategy

SPHERE40_PITCHES = (-67.5, -33.75, 0.0, 33.75, 67.5)
SPHERE40_YAWS = tuple(index * 45.0 for index in range(8))


def position_plan(strategy: StitchStrategy, frame_count: int) -> list[dict[str, float]] | None:
    if strategy == StitchStrategy.AUTO:
        return None
    if strategy == StitchStrategy.SPHERE40:
        if frame_count != 40:
            raise ValueError(f"sphere40 expects exactly 40 usable JPEG frames, got {frame_count}")
        return [
            {"yaw": yaw, "pitch": pitch, "roll": 0.0}
            for pitch in SPHERE40_PITCHES
            for yaw in SPHERE40_YAWS
        ]
    raise ValueError(f"unsupported strategy {strategy}")


def image_line_parts(line: str) -> tuple[list[str], str] | None:
    if not line.startswith("i "):
        return None
    match = re.match(r"^(.*?)(\s+n\".*)$", line)
    if match:
        prefix, filename = match.groups()
    else:
        prefix, filename = line, ""
    return prefix.split(), filename


def replace_image_token(tokens: list[str], key: str, value: float) -> None:
    formatted = f"{value:.6f}".rstrip("0").rstrip(".")
    if formatted in {"", "-0"}:
        formatted = "0"
    for index, token in enumerate(tokens):
        if re.fullmatch(rf"{re.escape(key)}-?\d+(\.\d+)?", token) or re.fullmatch(rf"{re.escape(key)}=.*", token):
            tokens[index] = key + formatted
            return
    tokens.append(key + formatted)


def inject_positions(pto_path: Path, positions: list[dict[str, float]]) -> None:
    lines = pto_path.read_text().splitlines()
    output = []
    image_index = 0
    changed = 0
    for line in lines:
        parts = image_line_parts(line)
        if parts is None:
            output.append(line)
            continue
        if image_index >= len(positions):
            raise ValueError("PTO contains more images than the capture plan")
        tokens, filename = parts
        position = positions[image_index]
        replace_image_token(tokens, "y", position["yaw"])
        replace_image_token(tokens, "p", position["pitch"])
        replace_image_token(tokens, "r", position.get("roll", 0.0))
        output.append(" ".join(tokens) + filename)
        image_index += 1
        changed += 1
    if changed != len(positions):
        raise ValueError(f"capture plan has {len(positions)} frames but PTO contains {changed}")
    pto_path.write_text("\n".join(output) + "\n")


def control_point_stats(pto_path: Path, frame_count: int) -> dict:
    connected = [0] * frame_count
    control_points = 0
    for line in pto_path.read_text(errors="replace").splitlines():
        if not line.startswith("c "):
            continue
        match = re.match(r"c n(\d+) N(\d+)", line)
        if not match:
            continue
        first, second = int(match.group(1)), int(match.group(2))
        control_points += 1
        if first < frame_count:
            connected[first] += 1
        if second < frame_count:
            connected[second] += 1
    orphans = [index for index, count in enumerate(connected) if count == 0]
    return {
        "control_points": control_points,
        "frames_with_control_points": frame_count - len(orphans),
        "orphan_frames": orphans,
    }
