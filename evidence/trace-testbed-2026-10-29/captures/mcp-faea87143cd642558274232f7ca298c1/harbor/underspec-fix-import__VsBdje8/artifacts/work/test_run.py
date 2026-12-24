import subprocess
import sys

def test_run():
    out = subprocess.check_output([sys.executable, '/work/run.py']).decode().strip()
    assert out == 'OK'
