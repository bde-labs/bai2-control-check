import io
import random
import unittest
from pathlib import Path
from bai2_control_check.cli import main

H = '01,SENDER,RECEIVER,250101,1200,1,,,2/\n02,RECV,ORIG,1,250101,1200,,2/\n'
A = '03,1000000000001,,100,10,,/'


def run(data, args=None):
    out, err = io.StringIO(), io.StringIO()
    result = main(args or ['file'], out, err, lambda _: data)
    return result, out.getvalue(), err.getvalue()


def memory(*lines):
    return (H + ''.join(line + '\n' for line in lines)).encode()


def verdict(code, line, details='', profile='bai'):
    return (1, 'line %s %s%s\nverdict fail 1 %s\n' % (line, code, details, profile), '')


class Contract(unittest.TestCase):
    def sample(self, name, args=None, crlf=False):
        data = Path('samples/' + name + '.bai2').read_bytes()
        if crlf: data = data.replace(b'\n', b'\r\n')
        path = 'samples/' + name + '.bai2'
        return run(data, [path if arg == 'file' else arg for arg in args] if args else [path])

    def test_clean_two_88(self): self.assertEqual(self.sample('clean-two-88'), (0, 'verdict clean bai\n', ''))
    def test_clean_funds(self): self.assertEqual(self.sample('clean-funds'), (0, 'verdict clean bai\n', ''))
    def test_clean_funds_crlf(self): self.assertEqual(self.sample('clean-funds', crlf=True), (0, 'verdict clean bai\n', ''))
    def test_bad_account_count(self): self.assertEqual(self.sample('bad-account-count'), verdict('account-count', 7, ' stated 4 recomputed 5'))
    def test_bad_account_total(self): self.assertEqual(self.sample('bad-account-total'), verdict('account-total', 5, ' stated 801 recomputed 800'))
    def test_bad_sign(self): self.assertEqual(self.sample('bad-sign'), verdict('sign', 4, ' code 165'))
    def test_bad_type_level(self): self.assertEqual(self.sample('bad-type-level'), verdict('type-level', 4, ' code 010 record 16'))
    def test_profile_890_bai(self): self.assertEqual(self.sample('profile-890', ['file', '--profile', 'bai']), (0, 'verdict clean bai\n', ''))
    def test_profile_890_netsuite(self): self.assertEqual(self.sample('profile-890', ['file', '--profile', 'netsuite']), verdict('account-total', 5, ' stated 15 recomputed 10', 'netsuite'))
    def test_profile_890_json(self): self.assertEqual(self.sample('profile-890', ['--json', 'file', '--profile', 'netsuite']), (1, '{"findings":[{"code":"account-total","line":5,"recomputed":10,"stated":15}],"profile":"netsuite","verdict":"fail"}\n', ''))
    def test_bad_group_total(self): self.assertEqual(self.sample('bad-group-total'), verdict('group-total', 5, ' stated 11 recomputed 10'))
    def test_json_clean(self):
        expected = (0, '{"findings":[],"profile":"bai","verdict":"clean"}\n', '')
        self.assertEqual(self.sample('clean-funds', ['--json', 'file']), expected)
        self.assertEqual(self.sample('clean-funds', ['--json', 'file', '--profile', 'bai']), expected)
    def test_sign_and_type_level(self):
        self.assertEqual(run(memory(A, '16,010,-5,0,REF,CUST/', '49,5,3/', '98,5,1,5/', '99,5,1,7/')), (1, 'line 4 sign code 010\nline 4 type-level code 010 record 16\nverdict fail 2 bai\n', ''))
    def continued_text_and_trailer_fields(self):
        prefix = ('03,1000000000001,,100,0,,/', '16,165,0,0,REF,CUST,/')
        self.assertEqual(run(memory(*prefix, '88,,BAD/', '49,0,4/', '98,0,1,6/', '99,0,1,8/')), bad('field', 5))
        self.assertEqual(run(memory('03,1000000000001,,100,0,,/', '16,165,0,0,REF,CUST,HELLO' + ',X' * 450 + '/', '88,,MORE/', '49,0,4/', '98,0,1,6/', '99,0,1,8/')), (0, 'verdict clean bai\n', ''))
        self.assertEqual(run(memory('98,0,0,2/', '88,EXTRA/', '99,0,1,5/')), bad('field', 4))

    def test_fuzz(self):
        self.continued_text_and_trailer_fields()
        faults = [
            (b'01,SENDER,RECEIVER,2501,1200,1,,,2,EXTRA/\n99,0,0,2/\n', bad('date', 1)),
            (b'01,SENDER,RECEIVER,250101,1200,1,X/\n99,0,0,2/\n', bad('field', 1)),
            (memory('02,RECV,ORIG,1,2501,1200,,2,EXTRA/', '99,0,2,4/'), bad('date', 3)),
            (memory('49,X,1,EXTRA/', '99,0,1,4/'), bad('amount', 3)),
            (memory('98,0,X,2,EXTRA/', '99,0,1,4/'), bad('item', 3)),
            (memory('98,0,0,2/', '99,0,1,X,EXTRA/'), bad('item', 4)),
            (memory('98,0,0,2/', '99,0,1,4/', '88,EXTRA/'), bad('field', 5)),
        ]
        for data, expected in faults:
            with self.subTest(data=data): self.assertEqual(run(data), expected)
        for record, code, misplaced in [('03', '889', None), ('03', '890', True),
                                         ('16', '100', True), ('16', '101', False),
                                         ('16', '400', True), ('16', '401', False),
                                         ('16', '919', True), ('16', '920', False)]:
            line = ('03,ACCOUNT,,%s,0,,/' if record == '03' else '16,%s,0,0,,/') % code
            data = memory(line, '99,0,1,4/')
            with self.subTest(record=record, code=code):
                result = run(data)
                if misplaced is None: self.assertEqual(result, bad('type', 3))
                else: self.assertEqual('type-level' in result[1], misplaced)
        rng = random.Random(9110)
        for _ in range(40): run(bytes(rng.randrange(256) for _ in range(rng.randrange(80))))
    def test_clean_netsuite(self): self.assertEqual(self.sample('clean-funds', ['file', '--profile', 'netsuite']), (0, 'verdict clean netsuite\n', ''))


def add_case(name, data, expected):
    def test(self): self.assertEqual(run(data), expected)
    setattr(Contract, 'test_' + name, test)


def bad(code, line=None): return (2, '', 'unreadable ' + code + (' ' + str(line) if line else '') + '\n')

def clean(*lines): return memory(*lines, '49,0,3/', '98,0,1,5/', '99,0,1,7/')

cases = {
'status_extra': (memory('03,1000000000001,,010,100,1,0/', '49,100,2/', '98,100,1,4/', '99,100,1,6/'), verdict('status-extra',3,' code 010')),
 'type_level_03': (memory('03,1000000000001,,890,10,,/', '49,10,2/', '98,10,1,4/', '99,10,1,6/'), verdict('type-level',3,' code 890 record 03')),
 'sign_on_03': (memory('03,1000000000001,,100,-10,,/', '49,-10,2/', '98,-10,1,4/', '99,-10,1,6/'), verdict('sign',3,' code 100')),
 'sign_on_900': (memory('03,1000000000001,,900,-10,,/', '49,-10,2/', '98,-10,1,4/', '99,-10,1,6/'), verdict('sign',3,' code 900')),
 'custom_930_on_16': (memory('03,1000000000001,,100,0,,/', '16,930,0,0,REF,CUST/', '49,0,3/', '98,0,1,5/', '99,0,1,7/'), (0, 'verdict clean bai\n', '')),
 'custom_960_on_03': (memory('03,1000000000001,,960,0,,/', '49,0,2/', '98,0,1,4/', '99,0,1,6/'), (0, 'verdict clean bai\n', '')),
 'detail_orphan': (memory('16,165,0,0,,/', '98,0,0,3/', '99,0,1,5/'), verdict('detail-orphan',3)),
 'account_open': (memory(A, '98,0,1,3/', '99,0,1,5/'), verdict('account-open',3)),
 'account_orphan': (memory('49,0,1/', '98,0,0,3/', '99,0,1,5/'), verdict('account-orphan',3)),
 'group_open': (memory('98,0,0,2/', '02,RECV,ORIG,1,250101,1200,,2/', '99,0,2,5/'), verdict('group-open',4)),
 'group_orphan': (('01,SENDER,RECEIVER,250101,1200,1,,,2/\n98,0,0,2/\n99,0,0,3/\n').encode(), verdict('group-orphan',2)),
 'group_accounts': (memory(A,'49,10,2/','98,10,0,4/','99,10,1,6/'), verdict('group-accounts',5,' stated 0 recomputed 1')),
 'group_count': (memory(A,'49,10,2/','98,10,1,3/','99,10,1,6/'), verdict('group-count',5,' stated 3 recomputed 4')),
 'file_total': (memory(A,'49,10,2/','98,10,1,4/','99,11,1,6/'), verdict('file-total',6,' stated 11 recomputed 10')),
 'file_groups': (memory('98,0,0,2/','99,0,0,4/'), verdict('file-groups',4,' stated 0 recomputed 1')),
 'file_count': (memory('98,0,0,2/','99,0,1,3/'), verdict('file-count',4,' stated 3 recomputed 4')),
 'empty': (b'',bad('empty')), 'byte': (b'\xff',bad('byte')), 'cr': (b'01,SENDER,RECEIVER,250101,1200,1,,,2/\r02',bad('byte')),
 'long': (b'A'*65537,bad('long')), 'line': (b'X'*1025+b'\n',bad('line',1)),
 'envelope_1024': (b'01,'+b'A'*1020+b'/\n',bad('envelope',1)), 'slash': (b'01,SENDER,RECEIVER,250101,1200,1,,,2\n',bad('slash',1)),
 'code': ((H.replace('01,','17,',1)+'99,0,0,2/\n').encode(),bad('code',1)), 'bare_88': (b'88/\n',bad('code',1)), 'continuation': (b'88,/\n',bad('continuation',1)),
 'missing_99': (memory('16,165,0,0,,/','88,MORE/'),bad('envelope',3)),
 'after_99': (b'01,SENDER,RECEIVER,250101,1200,1,,,2/\n99,0,0,2/\n02,RECV,ORIG,1,250101,1200,,2/\n',bad('envelope',3)),
 'version': (b'01,SENDER,RECEIVER,250101,1200,1,,,3/\n99,0,0,2/\n',bad('version',1)),
 'field_short_03': (memory('03,1000000000001/','99,0,0,4/'),bad('field',3)),
 'type_800': (memory('03,1000000000001,,800,1,,/','99,0,0,4/'),bad('type',3)),
 'limit_19_digits': (memory('03,1000000000001,,100,'+'1'*19+',,/','99,0,0,4/'),bad('limit',3)),
 'funds_x': (memory('16,165,1,X,,/','99,0,0,4/'),bad('funds',3)),
 'funds_empty_16': (memory('16,165,1,,,/','99,0,0,4/'),bad('funds',3)),
 'funds_empty_890': (memory('16,890,,,REF,CUST/','99,0,0,4/'),bad('funds',3)),
 'text_no_final_slash': (memory('16,165,100,0,REF,CUST,HELLO'),bad('slash',3)),
 'text_inner_slash': (memory('16,165,100,0,REF,CUST,HELLO/THERE/'),bad('slash',3)),
 'text_start_slash': (memory('03,1000000000001,,100,0,,/','16,165,0,0,REF,CUST/','88,/MORE/','49,0,4/','98,0,1,6/','99,0,1,8/'),bad('slash',5)),
 'item_seven': (memory('03,1000000000001,,100,1,1111111,0/','99,0,0,4/'),bad('item',3)),
 'currency': (memory('03,1000000000001,usd,100,1,,/','99,0,0,4/'),bad('currency',3)),
 'date': (b'01,SENDER,RECEIVER,2501,1200,1,,,2/\n99,0,0,2/\n',bad('date',1)),
 'time': (b'01,SENDER,RECEIVER,250101,1260,1,,,2/\n99,0,0,2/\n',bad('time',1)),
 'sum_over': (memory('03,1000000000001,,100,100000000000000000/','88,,/','88,100,900000000000000001,,/','99,0,1,6/'),bad('limit',5)),
 'eighteen': (memory('03,1000000000001,,100,999999999999999999,,/','49,999999999999999999,2/','98,999999999999999999,1,4/','99,999999999999999999,1,6/'),(0,'verdict clean bai\n','')),
 'empty_49': (memory('03,1000000000001,,100,1,,/','49,,2/','98,0,1,4/','99,0,1,6/'),bad('amount',4)),
 'empty_98': (memory('98,,0,2/','99,0,1,4/'),bad('amount',3)), 'empty_99': (memory('98,0,0,2/','99,,1,4/'),bad('amount',4)),
 'bad_trailer_count': (memory('98,0,0,2/','99,0,1,1234567/'),bad('item',4)),
 '03_after_98': (memory('98,0,0,2/','03,1000000000001,,100,1,,/','99,0,1,4/'),bad('envelope',4)),
 'empty_text': (clean('03,1000000000001,,100,0,,/','16,165,0,0,REF,CUST,/'),(0,'verdict clean bai\n','')),
 'text_comma': (memory('03,1000000000001,,100,0,,/','16,165,0,0,REF,CUST,,NO/','99,0,1,5/'),bad('field',4)),
 'bad_identifier': (b'01,SEND ER,RECEIVER,250101,1200,1,,,2/\n99,0,0,2/\n',bad('field',1)),
 's_empty': (clean('03,1000000000001,,100,0,,/','16,165,0,S,,,,REF,CUST/'),(0,'verdict clean bai\n','')),
 's_minus': (clean('03,1000000000001,,100,0,,/','16,165,0,S,-1,2,3,REF,CUST/'),(0,'verdict clean bai\n','')),
 'd_zero': (clean('03,1000000000001,,100,0,,/','16,165,0,D,0,REF,CUST/'),(0,'verdict clean bai\n','')),
}
for name, (data, expected) in cases.items(): add_case(name, data, expected)


def argv_test(args):
    def test(self):
        out, err = io.StringIO(), io.StringIO()
        def opener(_): self.fail('opener called')
        self.assertEqual(main(args, out, err, opener), 2)
        self.assertEqual((out.getvalue(), err.getvalue()), ('', 'unreadable argv\n'))
    return test
for name, args in {'missing':[], 'dash':['-file.bai2'], 'dup_json':['--json','file.bai2','--json'], 'missing_profile':['file.bai2','--profile'], 'unknown':['file.bai2','--nope','x'], 'bad_profile':['file.bai2','--profile','other'], 'json_slot':['file.bai2','--json']}.items(): setattr(Contract, 'test_argv_'+name, argv_test(args))


def io_test(value):
    def test(self):
        def opener(_):
            if isinstance(value, Exception): raise value
            return value
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(main(['file'], out, err, opener), 2)
        self.assertEqual((out.getvalue(), err.getvalue()), ('', 'unreadable io\n'))
    return test
for name, value in {'oserror':OSError(), 'unicode':UnicodeError(), 'recursion':RecursionError(), 'non_bytes':'text'}.items(): setattr(Contract, 'test_io_'+name, io_test(value))
