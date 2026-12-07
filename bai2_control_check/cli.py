import json
import re
import sys
from typing import Any, Callable, Dict, List, NoReturn, Optional, Sequence, TextIO, Tuple

Field = Tuple[str, int]
Record = Dict[str, Any]
Finding = Dict[str, Any]

# Inclusive type-code ranges and detail codes excluded by each profile.
# Record 03 accepts 900-999. Record 16 accepts 920-999 and rejects 900-919.
# Codes 900-919 are status codes for placement only. A minus on them is sign.
# A minus is legal only for 001-099, and only on record 03.
RULES = {"ranges": ((1, 99), (100, 799), (890, 890), (900, 999)),
         "invalid_placement": {"03": ((890, 890),),
                               "16": ((1, 100), (400, 400), (900, 919))},
         "unsigned_03": ((100, 799), (890, 890), (900, 999)),
         "status": ((1, 99), (900, 919)),
         "profiles": {"bai": (), "netsuite": (890,)}}


def in_ranges(number: int, ranges: Tuple[Tuple[int, int], ...]) -> bool:
    return any(lo <= number <= hi for lo, hi in ranges)
RANK = {name: i for i, name in enumerate(("sign", "type-level", "status-extra", "detail-orphan", "account-open", "account-orphan", "account-total", "account-count", "group-open", "group-orphan", "group-total", "group-accounts", "group-count", "file-total", "file-groups", "file-count"))}


class Unreadable(Exception):
    def __init__(self, code: str, line: Optional[int] = None) -> None:
        self.code, self.line = code, line


def fail(code: str, line: Optional[int] = None) -> NoReturn:
    raise Unreadable(code, line)


def matches(pattern: str, value: str) -> bool:
    return re.fullmatch(pattern, value, flags=re.ASCII) is not None


def read_records(data: bytes) -> List[Record]:
    if not isinstance(data, bytes):
        fail('io')
    if not data:
        fail('empty')
    if len(data) > 65536:
        fail('long')
    for i, b in enumerate(data):
        if not (b == 10 or 32 <= b <= 126 or (b == 13 and i + 1 < len(data) and data[i + 1] == 10)):
            fail('byte')
    lines = data.decode('ascii').split('\n')
    if lines[-1] == '':
        lines.pop()
    records = []
    for n, raw in enumerate(lines, 1):
        if n > 2000:
            fail('limit', n)
        line = raw.removesuffix('\r') if hasattr(raw, 'removesuffix') else raw[:-1] if raw.endswith('\r') else raw
        if not line or len(line) > 1024:
            fail('line', n)
        # One slash ends every physical line. A slash in record 16 text is slash.
        if line.count('/') != 1 or not line.endswith('/'):
            fail('slash', n)
        code, sep, body = line[:-1].partition(',')
        if not sep or code not in ('01', '02', '03', '16', '49', '88', '98', '99'):
            fail('code', n)
        fields = [(x, n) for x in body.split(',')]
        if code == '88':
            if not records:
                fail('continuation', n)
            records[-1]['chunks'].append((body, n))
            records[-1]['fields'].extend(fields)
            records[-1]['end'] = n
        else:
            records.append(dict(code=code, line=n, end=n, fields=fields, chunks=[(body, n)]))
        if records[-1]['code'] != '16' and len(records[-1]['fields']) > 400:
            fail('limit', n)
    if not records or records[0]['code'] != '01':
        fail('envelope', records[0]['line'] if records else 1)
    group = False
    for i, rec in enumerate(records):
        c, n = rec['code'], rec['line']
        if (c == '01' and i != 0) or (i and records[i-1]['code'] == '99'):
            fail('envelope', n)
        if c == '02':
            group = True
        elif c == '98':
            group = False
        elif c == '03' and not group:
            fail('envelope', n)
    if records[-1]['code'] != '99':
        fail('envelope', records[-1]['line'])
    return records


class Parser:
    def __init__(self, profile: str) -> None:
        self.profile = profile
        self.findings = []
        self.account = None
        self.group = None
        self.file_total = 0
        self.groups = 0

    def finding(self, code: str, line: int, **extra: Any) -> None:
        self.findings.append(dict(code=code, line=line, **extra))

    def compare(self, code: str, field: Tuple[int, int], computed: int) -> None:
        value, line = field
        if value != computed:
            self.finding(code, line, stated=value, recomputed=computed)

    def add(self, a: int, b: int, line: int) -> int:
        result = a + b
        if abs(result) > 10**18:
            fail('limit', line)
        return result

    def amount(self, field: Field, required: bool = False) -> int:
        value, line = field
        if sum(c.isdigit() for c in value) > 18:
            fail('limit', line)
        if not value and not required:
            return 0
        if not matches(r'[+-]?[0-9]+', value):
            fail('amount', line)
        return int(value)

    def count(self, field: Field, optional: bool = False) -> Optional[int]:
        value, line = field
        if optional and not value:
            return
        if not matches(r'[0-9]{1,6}', value):
            fail('item', line)
        return int(value)

    def identifier(self, field: Field, maximum: int, optional: bool = False) -> None:
        value, line = field
        if not (optional and not value) and not matches('[A-Za-z0-9]{1,%d}' % maximum, value):
            fail('field', line)

    def currency(self, field: Field) -> None:
        if field[0] and not matches('[A-Z]{3}', field[0]):
            fail('currency', field[1])

    def date(self, field: Field) -> None:
        if not matches('[0-9]{6}', field[0]):
            fail('date', field[1])

    def time(self, field: Field, optional: bool = False) -> None:
        value, line = field
        if optional and not value:
            return
        if not matches('[0-9]{4}', value) or not (int(value[:2]) < 24 and int(value[2:]) < 60 or value in ('2400', '9999')):
            fail('time', line)

    def funds(self, fields: List[Field], index: int, record: str, line: int) -> int:
        if index >= len(fields):
            fail('funds', line)
        value, n = fields[index]; index += 1
        # Empty funds type is legal only on record 03. Record 16 reports funds.
        if value in ('0', '1', '2', 'Z') or (value == '' and record == '03'):
            return index
        if value == 'S':
            if index + 3 > len(fields): fail('funds', n)
            for field in fields[index:index+3]: self.amount(field)
            return index + 3
        if value == 'V':
            if index + 2 > len(fields): fail('funds', n)
            self.date(fields[index]); self.time(fields[index+1], True)
            return index + 2
        if value == 'D':
            if index >= len(fields): fail('funds', n)
            count, cn = fields[index]; index += 1
            if not matches('[0-9]+', count): fail('funds', cn)
            if int(count) > 20: fail('limit', cn)
            for _ in range(int(count)):
                if index + 2 > len(fields): fail('funds', n)
                if not matches('[0-9]{1,4}', fields[index][0]): fail('funds', fields[index][1])
                self.amount(fields[index+1]); index += 2
            return index
        fail('funds', n)

    def typed(self, fields: List[Field], index: int, record: str) -> Tuple[int, int]:
        typ, line = fields[index]
        if not matches('[0-9]{3}', typ) or not in_ranges(int(typ), RULES['ranges']):
            fail('type', line)
        number = int(typ)
        if index + 1 >= len(fields): fail('field', line)
        amount = self.amount(fields[index+1])
        if fields[index+1][0].startswith('-') and (record == '16' or in_ranges(number, RULES['unsigned_03'])):
            self.finding('sign', fields[index+1][1], type=typ)
        if in_ranges(number, RULES['invalid_placement'][record]):
            self.finding('type-level', line, type=typ, record=record)
        return number, amount

    def close_account(self) -> None:
        if self.account is not None:
            self.finding('account-open', self.account['line'])
            self.account = None

    def close_group(self) -> None:
        self.close_account()
        if self.group is not None:
            self.finding('group-open', self.group['line'])
            self.group = None

    def parse(self, records: List[Record]) -> List[Finding]:
        for rec in records:
            c, n, end, f = rec['code'], rec['line'], rec['end'], rec['fields']
            if c in ('01', '02'):
                expected = 8 if c == '01' else 7
                def slot(index: int) -> Field:
                    if index >= len(f): fail('field', n)
                    return f[index]
                self.identifier(slot(0), 18, c == '02'); self.identifier(slot(1), 18)
                if c == '01':
                    self.date(slot(2)); self.time(slot(3)); self.identifier(slot(4), 10)
                    for index in (5, 6):
                        field = slot(index)
                        if field[0] and not matches('[0-9]{1,4}', field[0]): fail('field', field[1])
                    version = slot(7)
                    if version[0] != '2': fail('version', version[1])
                    if len(f) > expected: fail('field', f[expected][1])
                else:
                    status = slot(2)
                    if status[0] not in ('1','2','3','4'): fail('field', status[1])
                    self.date(slot(3)); self.time(slot(4), True); self.currency(slot(5))
                    modifier = slot(6)
                    if modifier[0] not in ('','1','2','3','4'): fail('field', modifier[1])
                    if len(f) > expected: fail('field', f[expected][1])
                    self.close_group(); self.groups += 1
                    self.group = dict(line=n, total=0, accounts=0)
            elif c == '03':
                if len(f) < 5: fail('field', n)
                self.identifier(f[0], 35); self.currency(f[1]); self.close_account()
                self.account = dict(line=n, total=0)
                self.group['accounts'] += 1
                if len(f) == 6 and all(not x[0] for x in f[2:]): continue
                i = 2
                while i < len(f):
                    if not f[i][0]: fail('field', f[i][1])
                    typ, amount = self.typed(f, i, c)
                    if i + 2 >= len(f): fail('field', f[i][1])
                    self.count(f[i+2], True)
                    if i + 3 >= len(f): fail('funds', f[i][1])
                    if in_ranges(typ, RULES['status']) and (f[i+2][0] or f[i+3][0]):
                        self.finding('status-extra', f[i][1], type=f[i][0])
                    self.account['total'] = self.add(self.account['total'], amount, f[i+1][1])
                    i = self.funds(f, i+3, c, f[i][1])
            elif c == '16':
                if len(f) < 3: fail('field', n)
                typ, amount = self.typed(f, 0, c)
                i = self.funds(f, 2, c, n)
                if i + 2 > len(f): fail('field', n)
                self.identifier(f[i], 76, True); self.identifier(f[i+1], 76, True)
                # Commas separate text pieces only within a physical chunk.
                text = ''
                text_line = n
                previous_line = None
                for piece, piece_line in f[i+2:]:
                    if previous_line == piece_line:
                        if not text:
                            text_line = piece_line
                        text += ','
                    if not text and piece:
                        text_line = piece_line
                    text += piece
                    previous_line = piece_line
                if text.startswith((',', '/')):
                    fail('field', text_line)
                if self.account is None: self.finding('detail-orphan', n)
                elif typ not in RULES['profiles'][self.profile]:
                    self.account['total'] = self.add(self.account['total'], amount, f[1][1])
            else:
                size = 2 if c == '49' else 3
                total = (self.amount(f[0], True), f[0][1])
                counts = []
                for index in range(1, size):
                    if index >= len(f): fail('field', n)
                    counts.append((self.count(f[index]), f[index][1]))
                if len(f) > size: fail('field', f[size][1])
                if c == '49':
                    if self.account is None: self.finding('account-orphan', f[0][1])
                    else:
                        self.compare('account-total', total, self.account['total'])
                        self.compare('account-count', counts[0], end - self.account['line'] + 1)
                        if self.group is not None: self.group['total'] = self.add(self.group['total'], total[0], f[0][1])
                        self.account = None
                elif c == '98':
                    self.close_account()
                    if self.group is None: self.finding('group-orphan', f[0][1])
                    else:
                        self.compare('group-total', total, self.group['total'])
                        self.compare('group-accounts', counts[0], self.group['accounts'])
                        self.compare('group-count', counts[1], end - self.group['line'] + 1)
                        self.file_total = self.add(self.file_total, total[0], f[0][1]); self.group = None
                else:
                    self.close_group()
                    self.compare('file-total', total, self.file_total)
                    self.compare('file-groups', counts[0], self.groups)
                    self.compare('file-count', counts[1], end)
        return sorted(self.findings, key=lambda x: (x['line'], RANK[x['code']], x['code']))


def main(argv: Optional[Sequence[str]] = None, stdout: Optional[TextIO] = None,
         stderr: Optional[TextIO] = None,
         opener: Optional[Callable[[str], bytes]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    try:
        json_mode = bool(argv and argv[0] == '--json')
        if json_mode: argv = argv[1:]
        if len(argv) not in (1, 3) or not argv[0] or argv[0].startswith('-') or (len(argv) == 3 and (argv[1] != '--profile' or argv[2] not in RULES['profiles'])):
            fail('argv')
        profile = argv[2] if len(argv) == 3 else 'bai'
        try:
            if opener is None:
                with open(argv[0], 'rb') as file: data = file.read(65537)
            else: data = opener(argv[0])
        except (OSError, UnicodeError, RecursionError): fail('io')
        findings = Parser(profile).parse(read_records(data))
        verdict = 'fail' if findings else 'clean'
        if json_mode:
            stdout.write(json.dumps(dict(findings=findings, profile=profile, verdict=verdict), sort_keys=True, separators=(',', ':')) + '\n')
        else:
            for f in findings:
                line = 'line %s %s' % (f['line'], f['code'])
                if 'stated' in f: line += ' stated %s recomputed %s' % (f['stated'], f['recomputed'])
                if 'type' in f: line += ' code ' + f['type']
                if 'record' in f: line += ' record ' + f['record']
                stdout.write(line + '\n')
            stdout.write('verdict %s%s %s\n' % (verdict, ' ' + str(len(findings)) if findings else '', profile))
        return int(bool(findings))
    except Unreadable as exc:
        stderr.write('unreadable ' + exc.code + (' ' + str(exc.line) if exc.line is not None else '') + '\n')
        return 2
