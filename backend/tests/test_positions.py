from pathlib import Path

from app.positions import control_point_stats, inject_positions, position_plan
from app.models import StitchStrategy


def test_sphere40_plan_order_and_count():
    positions = position_plan(StitchStrategy.SPHERE40, 40)
    assert positions is not None
    assert len(positions) == 40
    assert positions[0] == {"yaw": 0.0, "pitch": -67.5, "roll": 0.0}
    assert positions[1]["yaw"] == 45.0
    assert positions[8]["pitch"] == -33.75
    assert positions[-1]["pitch"] == 67.5
    assert positions[-1]["yaw"] == 315.0


def test_sphere40_requires_exact_count():
    try:
        position_plan(StitchStrategy.SPHERE40, 39)
    except ValueError as exc:
        assert "exactly 40" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_inject_positions_rewrites_numeric_and_linked_tokens(tmp_path: Path):
    pto = tmp_path / "project.pto"
    pto.write_text(
        '#hugin_ptoversion 2\n'
        'i w400 h300 f0 v67.5 r0 p0 y0 n"one.jpg"\n'
        'i w400 h300 f0 v=0 r=0 p=0 y=0 n"two.jpg"\n'
    )
    inject_positions(pto, [
        {"yaw": 45.0, "pitch": -33.75, "roll": 0.0},
        {"yaw": 315.0, "pitch": 67.5, "roll": 0.0},
    ])
    lines = pto.read_text().splitlines()
    assert 'r0 p-33.75 y45 n"one.jpg"' in lines[1]
    assert 'r0 p67.5 y315 n"two.jpg"' in lines[2]


def test_control_point_stats_identifies_orphans(tmp_path: Path):
    pto = tmp_path / "project.pto"
    pto.write_text('c n0 N1 x1 y2 X3 Y4\nc n1 N2 x1 y2 X3 Y4\n')
    stats = control_point_stats(pto, 4)
    assert stats["control_points"] == 2
    assert stats["frames_with_control_points"] == 3
    assert stats["orphan_frames"] == [3]
