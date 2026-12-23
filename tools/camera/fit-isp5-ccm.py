import argparse
import struct
import subprocess
from pathlib import Path


PROFILES = {
    "ov16a10": (10, 35),
    "imx355": (3, 35),
    "gc02k0": (6, 15),
}
UNITY = 512


def anchors(directory, model):
    stem = f"{model}_mipi_raw"
    if model == "imx355" and (directory / f"{stem}_lafite_tuning.so").is_file():
        stem += "_lafite"
    path = directory / f"{stem}_tuning.so"
    data = path.read_bytes()
    prefix = stem.replace("_", "") + "_CCM_"
    symbols = subprocess.check_output(["nm", "-DS", "--defined-only", path], text=True)
    records = set()
    for index in range(PROFILES[model][0]):
        name = f"{prefix}{index * 6:04}"
        matches = [line.split() for line in symbols.splitlines() if line.endswith(" " + name)]
        if len(matches) != 1:
            raise ValueError(f"missing or ambiguous symbol {name}")
        address, size, kind, _ = matches[0]
        start = int(address, 16)
        if kind != "R" or int(size, 16) != 6 * 376 or start + 6 * 376 > len(data):
            raise ValueError(f"unexpected layout for {name}")
        for offset in range(start, start + 6 * 376, 376):
            records.add(data[offset:offset + 376])

    if len(records) != 1:
        raise ValueError(f"{model}: multiple CCM profiles")
    record = records.pop()
    if struct.unpack_from("<4I", record) != (5, 1, 2, 2):
        raise ValueError(f"{model}: unknown CCM header")

    tables = []
    for slot in range(5):
        red, green, blue = struct.unpack_from("<3I", record, 256 + slot * 12)
        if green != UNITY or not (256 <= red <= 2048 and 256 <= blue <= 2048):
            raise ValueError(f"{model}: invalid gain reference")
        matrix = []
        for row in range(3):
            values = struct.unpack_from("<4H", record, 16 + slot * 24 + row * 8)
            if values[3] or max(values) >= 8192:
                raise ValueError(f"{model}: unknown coefficient format")
            coeff = [(value ^ 4096) - 4096 for value in values[:3]]
            if sum(coeff) != UNITY:
                raise ValueError(f"{model}: non-neutral matrix")
            matrix.extend(coeff)
        tables.append((red / (red + blue), matrix))

    if tables[0][1] != tables[1][1]:
        raise ValueError(f"{model}: unexpected warm reference")
    output = []
    for group in [(1,), (2, 3), (4,)]:
        position = round(4096 * sum(tables[idx][0] for idx in group) / len(group))
        matrix = [sum(tables[idx][1][cell] for idx in group) / len(group) for cell in range(9)]
        output.append((position, matrix))
    if not output[0][0] < output[1][0] < output[2][0]:
        raise ValueError(f"{model}: unordered gains")
    return output


def blend(matrix, percent):
    values = [round(value * percent / 100) for value in matrix]
    for base in (0, 3, 6):
        values[base + base // 3] += UNITY - sum(values[base:base + 3])
    return values


def main():
    parser = argparse.ArgumentParser(description="Fit Q9 color profiles from PECM30 C.05 ODM tables")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        for model, (_, percent) in PROFILES.items():
            print(f"{model} ({percent}%):")
            for position, matrix in anchors(args.directory, model):
                values = blend(matrix, percent)
                print(f"  {position}: {', '.join(map(str, values))}")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
