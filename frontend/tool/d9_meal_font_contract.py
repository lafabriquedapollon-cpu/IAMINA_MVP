# Validate the bundled, eager meal font contract; no network access.
import hashlib
import json
from pathlib import Path
root = Path(__file__).resolve().parents[1]
fonts = root / 'assets/fonts/d9_local'
receipt = json.loads((fonts / 'provenance.json').read_text())
expected = {'emoji0.woff2':'928e12b560823ba9fe0de01abbdbf35c40fb4c4f27700d4b27b884240df84e1a',
            'emoji6.woff2':'1880e91255718a7d7b4587a5525bc46b2e37b32d788850f09cc1bdf2ffd74851',
            'emoji7.woff2':'ff36706720fd0d853059b1025d7d0928fa71d9eba8fd2a4afe86191fc3657eef'}
assert receipt['license']=='OFL-1.1'
assert {f['file']:f['sha256'] for f in receipt['fonts']}==expected
assert hashlib.sha256((fonts/'OFL.txt').read_bytes()).hexdigest()==receipt['license_sha256']=='ac564676d10054a8445923dfc2dfb13c042d97888bd27c1b6ec6dfe89a9d8d62'
manifest=(root/'pubspec.yaml').read_text()
for name,digest in expected.items():
    data=(fonts/name).read_bytes()
    assert data[:4]==b'wOF2' and hashlib.sha256(data).hexdigest()==digest
    assert 'family: D9Emoji'+name[5]+ '\n      fonts:\n        - asset: assets/fonts/d9_local/'+name in manifest
for asset in ('OFL.txt','provenance.json'):
    assert '    - assets/fonts/d9_local/'+asset in manifest
assert sum((fonts/n).stat().st_size for n in expected)==1035224
print('D9_LOCAL_MEAL_FONT_CONTRACT_PASS')
