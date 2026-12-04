from pathlib import Path
import subprocess
def test_production_network_selection_replay(tmp_path):
    root=Path(__file__).resolve().parents[2];binary=tmp_path/'network-selection'
    subprocess.run(['c++','-std=c++17','-include','initializer_list','-I'+str(root/'firmware/src'),str(Path(__file__).with_name('network_selection33.cpp')),'-o',str(binary)],check=True,capture_output=True)
    text=subprocess.check_output([str(binary)],text=True)
    assert 'enabled=0 rounds=10 attempts=20' in text
    assert 'enabled=1 rounds=10 attempts=13' in text
