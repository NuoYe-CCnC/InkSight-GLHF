import json
import shutil
import subprocess
from pathlib import Path
import pytest


def test_production_apple_reader_selftest(tmp_path):
    if not shutil.which('swiftc'):
        pytest.skip('Swift compiler unavailable')
    source=Path(__file__).resolve().parents[3]/'shared/tools/app/macos/AppleSubscriptionReader.swift'
    main=tmp_path/'main.swift'
    main.write_text('import AppKit\nlet reader=AppleSubscriptionReader(URL(fileURLWithPath:CommandLine.arguments[1]),"selftest"){_ in}\nreader.selftest()\n')
    binary=tmp_path/'reader'
    subprocess.run(['swiftc',str(source),str(main),'-o',str(binary)],capture_output=True,check=True)
    subprocess.run([str(binary),str(tmp_path)],capture_output=True,check=True)
    data=json.loads((tmp_path/'result-selftest.json').read_text())
    assert data['outcome']=='selftest_passed',data['AX_scans']
    assert len(data['AX_scans'])>=30
