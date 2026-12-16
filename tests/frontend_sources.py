"""Read the complete feature when checking markup in split modules."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'static'


def feature_source(name):
    return '\n'.join(p.read_text(encoding='utf-8') for p in
                     [STATIC / name, *sorted((STATIC / 'app').glob('*' + Path(name).suffix))])
