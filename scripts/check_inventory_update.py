import hashlib
import json
import re
import sys
from pathlib import Path

MAX_BYTES = 16_384
FIELDS = {'generation', 'source_sha', 'inventory_sha256', 'case_ids'}


def read_inventory(path):
    with Path(path).open('rb') as source:
        raw = source.read(MAX_BYTES + 1)
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError('invalid inventory size')
    record = json.loads(raw)
    if type(record) is not dict or record.keys() != FIELDS:
        raise ValueError('invalid inventory fields')
    if raw != (json.dumps(record, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii'):
        raise ValueError('inventory must use canonical JSON')
    generation = record['generation']
    if type(generation) is not int or not 1 <= generation <= 999_999_999:
        raise ValueError('invalid generation')
    source_sha = record['source_sha']
    if type(source_sha) is not str or not re.fullmatch('[a-f0-9]{40}', source_sha):
        raise ValueError('invalid source commit')
    cases = record['case_ids']
    if (type(cases) is not list or not cases or
            any(type(case) is not str or not case.isascii() or not case.isprintable() for case in cases) or
            len(set(cases)) != len(cases)):
        raise ValueError('invalid test IDs')
    digest = hashlib.sha256(('\n'.join(cases) + '\n').encode('ascii')).hexdigest()
    if record['inventory_sha256'] != digest:
        raise ValueError('inventory checksum mismatch')
    return generation


def main():
    if len(sys.argv) != 3:
        raise ValueError('expected base and proposed inventory files')
    base, proposed = map(read_inventory, sys.argv[1:])
    if proposed != base + 1:
        raise ValueError('proposed generation must be exactly one higher')
    print(f'PASS: inventory generation {base} -> {proposed}')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RecursionError) as error:
        message = str(error) if type(error) is ValueError else 'could not read inventory'
        raise SystemExit(f'BLOCKED: {message}') from None
