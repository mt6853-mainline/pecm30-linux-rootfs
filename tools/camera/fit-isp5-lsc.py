import argparse
import struct
from pathlib import Path

import numpy as np


PROFILES = {
    "ov16a10_mipi_raw_tuning.so": (4608, 3456, 3264, 1840),
    "imx355_mipi_raw_tuning.so": (3264, 2448, 3264, 1840),
    "gc02m1b_mipi_mono1_tuning.so": (1600, 1200, 1600, 1200),
    "gc02k0_mipi_raw_tuning.so": (1600, 1200, 1600, 1200),
}
BLOCKS = 16
UNITY = 4096


def green_tables(path, width, height):
    data = path.read_bytes()
    geometry = struct.pack("<BBHHHI", BLOCKS + 1, BLOCKS + 1, width, height, 0, 1)
    start = data.find(geometry)
    if (start < 8 or data[start - 8:start - 4] != struct.pack("<I", 5)
            or data.find(geometry, start + 1) != -1):
        raise ValueError(f"{path.name}: expected one PECM30 v5 shading header")

    shape = (3, BLOCKS, BLOCKS, 4, 12)
    coeff = np.frombuffer(data, "<u2", count=int(np.prod(shape)), offset=start - 8 + 116)
    constants = coeff.reshape(shape)[..., 11]
    green = constants[..., 1].astype(float)
    center = green[:, BLOCKS // 2, BLOCKS // 2]
    if (not np.array_equal(green, constants[..., 2]) or np.any(green >= 32768)
            or np.any(green < UNITY * 0.9) or np.any(abs(center - UNITY) > 64)):
        raise ValueError(f"{path.name}: unexpected green gains")
    return green


def fit(path, width, height, crop_width, crop_height):
    green = green_tables(path, width, height)
    axis = np.arange(BLOCKS) * (2.0 / BLOCKS) - 1
    horizontal, vertical = np.meshgrid(axis * width / crop_width, axis * height / crop_height)
    inside = (abs(horizontal) <= 1) & (abs(vertical) <= 1)
    design = np.column_stack((horizontal[inside] ** 2, vertical[inside] ** 2))
    response = green[:, inside].T - UNITY
    slopes = np.linalg.lstsq(design, response, rcond=None)[0]
    return np.rint(np.median(slopes, axis=1) / 4).astype(int)


def main():
    parser = argparse.ArgumentParser(description="Fit PECM30 ISP5 edge gains from stock C.05 tables")
    parser.add_argument("directory", type=Path, help="directory with the four ODM tuning libraries")
    args = parser.parse_args()
    try:
        for filename, geometry in PROFILES.items():
            horizontal, vertical = fit(args.directory / filename, *geometry)
            print(f"{filename.split('_')[0]}: lsc_edge_x={horizontal} lsc_edge_y={vertical}")
            if geometry[:2] != geometry[2:]:
                horizontal, vertical = fit(args.directory / filename, *geometry[:2], *geometry[:2])
                print(f"{filename.split('_')[0]}: bin_edge_x={horizontal} bin_edge_y={vertical}")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
