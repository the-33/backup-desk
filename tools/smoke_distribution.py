"""Run the frozen application with the actual Windows Qt platform plugin."""
import os
from pathlib import Path
import subprocess
import sys

if __name__ == '__main__':
    exe = Path(sys.argv[1]).resolve(strict=True)
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'windows'
    env.pop('QT_PLUGIN_PATH', None)
    env.pop('QT_QPA_PLATFORM_PLUGIN_PATH', None)
    subprocess.run([str(exe), '--distribution-smoke-test'], cwd=exe.parent, env=env, timeout=60, check=True)
    print('Frozen GUI self-test passed')
