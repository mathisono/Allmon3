"""Check the preserved live files, without accessing a host or starting services."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent
manifest = json.loads((root / 'manifest.json').read_text())
for relative, entry in manifest['files'].items():
    actual = hashlib.sha256((root / relative).read_bytes()).hexdigest()
    if actual != entry['sha256']:
        raise SystemExit(f'Hash mismatch: {relative}')
print(f"Verified {len(manifest['files'])} captured files")
