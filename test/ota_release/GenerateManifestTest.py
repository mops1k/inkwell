#!/usr/bin/env python3
"""Host tests for the two-image release manifest in scripts/generate_manifest.py."""

from __future__ import annotations

import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

VERSION = '1.2.3'
C3_PRIMARY = f'inkwell-{VERSION}.bin'
X4PRO_PRIMARY = f'inkwell-{VERSION}-x4pro.bin'
C3_BYTES = b'C3 shared test image\n'
S3_BYTES = b'X4 Pro S3 test image\n'

C3_ALIASES = ('firmware.bin', 'firmware-x3.bin', 'firmware-x4.bin')
X4PRO_ALIAS = 'firmware-x4pro.bin'
DEBUG_BINS = ('bootloader.bin', 'partitions.bin', 'bootloader-x4pro.bin', 'partitions-x4pro.bin')


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_dist(root: pathlib.Path, include_x4pro: bool = True,
              omit_from_sums: str | None = None) -> pathlib.Path:
    dist = root / 'dist'
    dist.mkdir()
    files = {name: C3_BYTES for name in (C3_PRIMARY, *C3_ALIASES)}
    files.update({name: f'c3 {name}\n'.encode() for name in DEBUG_BINS[:2]})
    if include_x4pro:
        files.update({name: S3_BYTES for name in (X4PRO_PRIMARY, X4PRO_ALIAS)})
        files.update({name: f's3 {name}\n'.encode() for name in DEBUG_BINS[2:]})
    for name, data in files.items():
        (dist / name).write_bytes(data)
    sums = ''.join(
        f'{sha256(data)}  {name}\n'
        for name, data in sorted(files.items())
        if name != omit_from_sums
    )
    (dist / 'SHA256SUMS').write_text(sums, encoding='utf-8')
    return dist


def run_generator(generator: pathlib.Path, dist: pathlib.Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(generator),
            '--dist',
            str(dist),
            '--version',
            VERSION,
            '--source-commit',
            'deadbeef',
            '--devices',
            'X3',
            'X4',
            *extra,
        ],
        text=True,
        capture_output=True,
    )


def test_two_image_manifest(generator: pathlib.Path, root: pathlib.Path) -> None:
    dist = make_dist(root)
    result = run_generator(generator, dist, '--x4pro-primary', X4PRO_PRIMARY)
    assert result.returncode == 0, result.stderr
    manifest = json.loads((dist / 'firmware-manifest.json').read_text(encoding='utf-8'))

    assert manifest['file'] == C3_PRIMARY
    assert manifest['devices'] == ['X3', 'X4']
    assert manifest['bytes'] == len(C3_BYTES)
    assert manifest['sha256'] == sha256(C3_BYTES)

    apps = manifest['applications']
    assert [entry['file'] for entry in apps[:2]] == [C3_PRIMARY, X4PRO_PRIMARY], apps
    by_file = {entry['file']: entry for entry in apps}
    assert by_file[C3_PRIMARY]['devices'] == ['X3', 'X4']
    assert by_file[X4PRO_PRIMARY]['devices'] == ['X4 Pro']
    assert by_file['firmware.bin']['devices'] == ['X3', 'X4']
    assert by_file['firmware-x3.bin']['devices'] == ['X3']
    assert by_file['firmware-x4.bin']['devices'] == ['X4']
    assert by_file[X4PRO_ALIAS]['devices'] == ['X4 Pro']
    assert by_file[X4PRO_PRIMARY]['bytes'] == len(S3_BYTES)
    assert by_file[X4PRO_PRIMARY]['sha256'] == sha256(S3_BYTES)
    assert not any(name in by_file for name in DEBUG_BINS)
    assert all(entry['hardware_tested'] is False for entry in apps)


def test_auto_detects_x4pro_primary(generator: pathlib.Path, root: pathlib.Path) -> None:
    dist = make_dist(root)
    result = run_generator(generator, dist)
    assert result.returncode == 0, result.stderr
    manifest = json.loads((dist / 'firmware-manifest.json').read_text(encoding='utf-8'))
    assert manifest['applications'][1]['file'] == X4PRO_PRIMARY


def test_missing_x4pro_primary_fails(generator: pathlib.Path, root: pathlib.Path) -> None:
    dist = make_dist(root, include_x4pro=False)
    result = run_generator(generator, dist, '--x4pro-primary', X4PRO_PRIMARY)
    assert result.returncode != 0
    assert 'missing' in result.stderr


def test_x4pro_alias_without_primary_fails(generator: pathlib.Path, root: pathlib.Path) -> None:
    dist = make_dist(root, include_x4pro=False)
    files = {path.name: path.read_bytes() for path in dist.glob('*.bin')}
    files[X4PRO_ALIAS] = S3_BYTES
    (dist / X4PRO_ALIAS).write_bytes(S3_BYTES)
    (dist / 'SHA256SUMS').write_text(
        ''.join(f'{sha256(data)}  {name}\n' for name, data in sorted(files.items())),
        encoding='utf-8',
    )
    result = run_generator(generator, dist)
    assert result.returncode != 0
    assert 'X4 Pro primary' in result.stderr


def test_sha256sums_must_cover_all_bins(generator: pathlib.Path, root: pathlib.Path) -> None:
    dist = make_dist(root, omit_from_sums='bootloader-x4pro.bin')
    result = run_generator(generator, dist, '--x4pro-primary', X4PRO_PRIMARY)
    assert result.returncode != 0
    assert 'SHA256SUMS' in result.stderr


def test_x4pro_device_rejected_in_c3_devices(generator: pathlib.Path, root: pathlib.Path) -> None:
    dist = make_dist(root)
    result = subprocess.run(
        [
            sys.executable,
            str(generator),
            '--dist',
            str(dist),
            '--version',
            VERSION,
            '--source-commit',
            'deadbeef',
            '--devices',
            'X3',
            'X4',
            'X4 Pro',
            '--x4pro-primary',
            X4PRO_PRIMARY,
        ],
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0
    assert 'X4 Pro must not be in the top-level C3 devices' in result.stderr


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit('usage: GenerateManifestTest.py <scripts/generate_manifest.py>')
    generator = pathlib.Path(sys.argv[1])
    tests = (
        test_two_image_manifest,
        test_auto_detects_x4pro_primary,
        test_missing_x4pro_primary_fails,
        test_x4pro_alias_without_primary_fails,
        test_sha256sums_must_cover_all_bins,
        test_x4pro_device_rejected_in_c3_devices,
    )
    for test in tests:
        with tempfile.TemporaryDirectory() as tmp:
            test(generator, pathlib.Path(tmp))
        print(f'PASS {test.__name__}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
