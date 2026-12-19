"""Optional external model download, SHA256 verified; not redistributed."""
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / '.cache/models/guitar-tab-omr'
EXPECTED = '833a45752eb99cf525ec2744c20d93175540b487f162caa38e554fc3c7fb0f7e'


def main():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    print('外部模型仅存本机缓存；上游授权条款见 https://huggingface.co/kk9293/guitar-tab-omr', flush=True)
    for name in ('config.json', 'vocab.json', 'best.pt'):
        destination = DIRECTORY / name
        if not destination.exists():
            temporary = destination.with_suffix(destination.suffix + '.download')
            with urllib.request.urlopen(f'https://huggingface.co/kk9293/guitar-tab-omr/resolve/main/{name}', timeout=60) as response, temporary.open('wb') as out:
                while chunk := response.read(1024 * 1024): out.write(chunk)
            temporary.replace(destination)
    if hashlib.sha256((DIRECTORY / 'best.pt').read_bytes()).hexdigest() != EXPECTED:
        raise ValueError('模型校验失败，不加载该文件')
    # Build/cache dependencies are kept out of the system Python environment.
    deps = ROOT / '.cache/python'
    sys.path.insert(0, str(deps))
    if any(importlib.util.find_spec(name) is None for name in ('torch', 'torchvision', 'timm', 'numpy', 'PIL')):
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--target', str(deps), '--cache-dir', str(ROOT / '.cache/pip'), 'torch>=2.6', 'torchvision', 'timm==1.0.30', 'numpy', 'Pillow'], check=True)
    print('模型已安装，界面中选择「本地模型识谱」即可。')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()
