"""Show or set the dock pose stored in a saved map (scheme_data.info<map_id>).

The scheme file is MRPT-serialised. Its first two CRobotPose2D objects are the
dock pose and the stand-off pose the robot uses when it leaves the dock; each
holds a CPose2D with x, y (metres) and phi (radians) as little-endian doubles.
The file has no checksum.

    q7_scheme_dock.py FILE                         print both poses
    q7_scheme_dock.py FILE OUT X Y DEG SX SY       write a copy with new poses

Use the values the robot logs after docking at the new place
("case2 update dock pose = (X,Y,DEGdeg), offset charge pose:(SX,SY,...)").
Install on the robot with an atomic rename while it is idle on the dock, then
restart everest-server so it loads the file (log: "Load scheme file success").
"""
from __future__ import annotations

import math
import struct
import sys

MARK = b"CRobotPose2D\x00\x87CPose2D\x01"


def pose_offsets(data: bytes) -> list[int]:
    found, start = [], 0
    while len(found) < 2:
        i = data.find(MARK, start)
        if i < 0:
            sys.exit("could not find two CRobotPose2D objects")
        found.append(i + len(MARK))
        start = i + 1
    return found


def read(data: bytes, off: int) -> tuple[float, float, float]:
    return struct.unpack_from("<3d", data, off)


def main() -> None:
    if len(sys.argv) not in (2, 8):
        sys.exit(__doc__)
    data = bytearray(open(sys.argv[1], "rb").read())
    dock, stand = pose_offsets(data)
    for name, off in (("dock", dock), ("stand-off", stand)):
        x, y, phi = read(data, off)
        print(f"{name:9} at {off:#x}: ({x:.3f}, {y:.3f}, {math.degrees(phi):.2f} deg)")
    if len(sys.argv) == 2:
        return
    x, y, deg, sx, sy = map(float, sys.argv[3:8])
    phi = math.radians(deg)
    struct.pack_into("<3d", data, dock, x, y, phi)
    struct.pack_into("<3d", data, stand, sx, sy, phi)
    with open(sys.argv[2], "wb") as out:
        out.write(data)
    print(f"wrote {sys.argv[2]}: dock ({x:.3f}, {y:.3f}, {deg:.2f} deg), stand-off ({sx:.3f}, {sy:.3f})")


if __name__ == "__main__":
    main()
