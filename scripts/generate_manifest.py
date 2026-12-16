#!/usr/bin/env python3
"""Generate firmware-manifest.json next to the release assets and verify it.

The format mirrors what upstream Paperio Reader publishes, so an Android client
or a release check can read either project's releases the same way:

    {
      "version": "1.2.0",
      "source_commit": "<sha>",
      "file": "inkwell-1.2.0.bin",
      "bytes": 5042399,
      "sha256": "<64 hex>",
      "devices": ["X3", "X4"],
      "hardware_tested": false,
      "applications": [
        {"file": "inkwell-1.2.0.bin", "bytes": ..., "sha256": "...",
         "devices": ["X3", "X4"], "hardware_tested": false},
        {"file": "inkwell-1.2.0-x4pro.bin", "bytes": ..., "sha256": "...",
         "devices": ["X4 Pro"], "hardware_tested": false},
        {"file": "firmware-x3.bin", "bytes": ..., "sha256": "...",
         "devices": ["X3"], "hardware_tested": false}
      ]
    }

Board mapping: the Inkwell C3 image serves X3 and X4 from one binary (both
FreeInk profiles are compiled in and the board is detected at runtime), so
`inkwell-<version>.bin` and the upstream-compatible `firmware.bin` alias carry
X3/X4, while `firmware-x3.bin` / `firmware-x4.bin` are the same bytes labelled
for one model each. X4 Pro is a separate ESP32-S3 image:
`inkwell-<version>-x4pro.bin` is its primary asset and `firmware-x4pro.bin` its
alias. The top-level file/bytes/sha256/devices always describe the C3 image.

The script fails closed: unknown `.bin` assets, a SHA256SUMS entry that is
missing or does not cover the files, or a manifest hash that does not match the
file on disk abort the release build instead of publishing something the device
cannot verify.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

MANIFEST_NAME = 'firmware-manifest.json'
SUMS_NAME = 'SHA256SUMS'

# Asset name -> devices the bytes are built for. Anything else is a mistake in
# the release pipeline and must not be published silently.
ASSET_DEVICES: dict[str, list[str]] = {
    'firmware.bin': [],  # filled with the top-level C3 devices
    'firmware-x3.bin': ['X3'],
    'firmware-x4.bin': ['X4'],
    'firmware-x4pro.bin': ['X4 Pro'],
}

# Published for completeness/debugging, not installable firmware.
IGNORED_ASSETS = {
    'bootloader.bin',
    'partitions.bin',
    'bootloader-x4pro.bin',
    'partitions-x4pro.bin',
}


def sha256_of(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def is_hex64(text: str) -> bool:
    return len(text) == 64 and all(c in '0123456789abcdefABCDEF' for c in text)


def read_sums(path: pathlib.Path) -> dict[str, str]:
    sums: dict[str, str] = {}
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            raise SystemExit(f'{path}: malformed line {raw!r}')
        digest, name = parts[0].strip().lower(), parts[1].strip()
        if name.startswith('./'):
            name = name[2:]
        if not is_hex64(digest):
            raise SystemExit(f'{path}: {name} has a malformed SHA-256')
        sums[name] = digest
    return sums


def build_manifest(dist: pathlib.Path, version: str, source_commit: str, devices: list[str],
                   hardware_tested: bool, primary_name: str,
                   x4pro_primary_name: str | None = None) -> dict:
    if 'X4 Pro' in devices:
        raise SystemExit('X4 Pro must not be in the top-level C3 devices; it has its own primary image')
    primary = dist / primary_name
    if not primary.is_file():
        raise SystemExit(f'primary image {primary} is missing')
    if x4pro_primary_name:
        if x4pro_primary_name == primary_name:
            raise SystemExit('X4 Pro primary image must be separate from the C3 primary image')
        x4pro_primary = dist / x4pro_primary_name
        if not x4pro_primary.is_file():
            raise SystemExit(f'X4 Pro primary image {x4pro_primary} is missing')

    names = []
    for path in sorted(dist.glob('*.bin')):
        if path.name in IGNORED_ASSETS:
            continue
        names.append(path.name)
    if primary_name not in names:
        raise SystemExit(f'primary image {primary_name} is missing from {dist}')
    if x4pro_primary_name and x4pro_primary_name not in names:
        raise SystemExit(f'X4 Pro primary image {x4pro_primary_name} is not a publishable .bin asset')
    if not x4pro_primary_name and 'firmware-x4pro.bin' in names:
        raise SystemExit('firmware-x4pro.bin is present but the X4 Pro primary image is missing')
    # A device takes the first application whose devices match. The shared C3
    # primary must precede firmware.bin / firmware-x3 / firmware-x4, and the
    # X4 Pro primary must precede firmware-x4pro; otherwise an alias would win.
    names.remove(primary_name)
    names.insert(0, primary_name)
    if x4pro_primary_name:
        names.remove(x4pro_primary_name)
        names.insert(1, x4pro_primary_name)

    applications = []
    for name in names:
        path = dist / name
        if name == primary_name:
            asset_devices = list(devices)
        elif name == x4pro_primary_name:
            asset_devices = ['X4 Pro']
        elif name in ASSET_DEVICES:
            asset_devices = list(ASSET_DEVICES[name]) or list(devices)
        else:
            raise SystemExit(f'unexpected release asset {name}: add it to ASSET_DEVICES or drop it')
        applications.append({
            'file': name,
            'bytes': path.stat().st_size,
            'sha256': sha256_of(path),
            'devices': asset_devices,
            'hardware_tested': hardware_tested,
        })

    if not applications:
        raise SystemExit(f'no .bin assets in {dist}')

    manifest = {
        'version': version,
        'source_commit': source_commit,
        'file': primary_name,
        'bytes': primary.stat().st_size,
        'sha256': sha256_of(primary),
        'devices': list(devices),
        'hardware_tested': hardware_tested,
        'applications': applications,
    }
    return manifest


def verify(dist: pathlib.Path, manifest: dict) -> None:
    sums_path = dist / SUMS_NAME
    if not sums_path.is_file():
        raise SystemExit(f'{sums_path} is missing: run sha256sum before the manifest')
    sums = read_sums(sums_path)

    all_bins = {path.name for path in dist.glob('*.bin')}
    if set(sums) != all_bins:
        missing = sorted(all_bins - set(sums))
        extra = sorted(set(sums) - all_bins)
        raise SystemExit(f'{SUMS_NAME} must cover exactly the .bin assets: missing={missing} extra={extra}')

    listed = {app['file'] for app in manifest['applications']}
    bins = all_bins - IGNORED_ASSETS
    if listed != bins:
        raise SystemExit(f'{SUMS_NAME} / manifest mismatch: manifest={sorted(listed)} files={sorted(bins)}')

    for app in manifest['applications']:
        path = dist / app['file']
        actual = sha256_of(path)
        if app['sha256'].lower() != actual:
            raise SystemExit(f'{app["file"]}: manifest sha256 {app["sha256"]} != file {actual}')
        if app['bytes'] != path.stat().st_size:
            raise SystemExit(f'{app["file"]}: manifest size {app["bytes"]} != file {path.stat().st_size}')
        if sums.get(app['file']) != actual:
            raise SystemExit(f'{app["file"]}: {SUMS_NAME} does not list the file sha256')

    primary = dist / manifest['file']
    if manifest['sha256'].lower() != sha256_of(primary):
        raise SystemExit(f'primary {manifest["file"]} sha256 does not match the file')

    print(f'manifest verified: {len(manifest["applications"])} application(s), '
          f'devices={",".join(manifest["devices"])}')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dist', required=True, type=pathlib.Path)
    parser.add_argument('--version', required=True)
    parser.add_argument('--source-commit', required=True)
    parser.add_argument('--devices', nargs='+', default=['X3', 'X4'],
                        help='devices served by the shared C3 image; X4 Pro is separate')
    parser.add_argument('--hardware-tested', default='false', choices=['true', 'false'])
    parser.add_argument('--primary', default=None, help='primary asset name, default inkwell-<version>.bin')
    parser.add_argument('--x4pro-primary', default=None,
                        help='X4 Pro primary asset name, default inkwell-<version>-x4pro.bin when present')
    args = parser.parse_args(argv)

    dist: pathlib.Path = args.dist
    if not dist.is_dir():
        raise SystemExit(f'{dist} is not a directory')

    primary_name = args.primary or f'inkwell-{args.version}.bin'
    x4pro_primary_name = args.x4pro_primary
    if not x4pro_primary_name:
        candidate = f'inkwell-{args.version}-x4pro.bin'
        if (dist / candidate).is_file():
            x4pro_primary_name = candidate
    manifest = build_manifest(dist, args.version, args.source_commit, list(args.devices),
                              args.hardware_tested == 'true', primary_name, x4pro_primary_name)
    verify(dist, manifest)

    out = dist / MANIFEST_NAME
    out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'wrote {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
