"""The grammar corpus: every accept and reject row of the annex, for every validator.

Python:  corpus.cases() gives one Case per row.
Shell:   python3 -I -B corpus.py DIR writes, per case, DIR/<id>/ticket,
         DIR/<id>/spec and DIR/<id>/expect, and DIR/index.tsv.

The rows are data in the notation of the annex: \\t \\n \\r \\0 \\xNN and \\\\ are one
byte each, {a*255} is a letter repeated. A change of the ticket is `replace` a
line, `drop` it, put lines `after` it, or `set` the line of that key. The size
and the hash of the spec are set in the ticket of every case.
"""
from __future__ import annotations

import collections
import hashlib
import os
import re
import sys

WORK_DIR = "/root/lha"           # the work directory of the sample host: every earlier folder lies in it

# id; what: the file under test; rule: the word the loader reports, "" = accepted;
# check: the word spec.py check reports where it differs from the loader, else ""
Case = collections.namedtuple("Case", "id what ticket spec rule check")

SAMPLE_TICKET = """\
format=lha-ticket/1
nonce=5b1e0c9a7f3d42e8a6c4b2d09e8f7a61
case=case-0001
host=web01
expect-hostname=web01.example.test
stage=s2-1
mode=gap
role=web-server
built=2026-12-22T03:00:00Z
not-after=2026-12-25T03:00:00Z
plan=c75bccf4839e3bcb90317713e0b7f3062a0e099013ca5f784457bd2b9d8c3354
spec=66b442a76bd07dd4c66ad3c77b29d0d09154673e64a7f4ea7192c7412b7c19b1
spec-bytes=304
kit-version=1.0.0
kit=85e6b149b8178fb6070b22caaf41945d5e35029a639060dd5f6ecc53d64f7dcb
grant=C8
grant=C10:hist-1
withhold=hist-1
declared=audit-halt:no
declared=exec-audit:no
declared=preload:/usr/lib64/libexample-monitor.so 0000000000000000000000000000000000000000000000000000000000000000
max-wall=3600
max-starts=154
max-timer-starts=194
max-preserve-starts=0
max-steps=3
max-out-kib=1048576
max-read-kib=8388608
max-preserve-kib=0
preserve-since=2026-09-01T00:00:00Z
preserve-days=30
gap-days=14
central-logs=no
earlier=/root/lha/s0
earlier=/root/lha/out-s0
max-load-pct=80
min-mem-avail-pct=10
max-load-wait=900
max-log-kib=262144
stop-load-pct=0
stop-mem-avail-pct=0
"""

SAMPLE_SPEC = r"""lha-spec/1\tstage=s2-1\tsteps=3\n
step\tid=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=4\n
step\tid=g1-since\ttemplate=fs-walk\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tsel=since\tsince=2026-10-04T00:00:00Z\n
step\tid=hist-1\ttemplate=rd-history\tserves=T-031\tneeds=c10\tset=h-all\tcap=256\n"""

STEP_ROWS = (
    ('A01', (), '', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public'),
    ('A02', (), '', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=4'),
    ('A03', (), '', '', False,
     r'id=g1-since\ttemplate=fs-walk\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tsel=since\tsince=2026-10-04T00:00:00Z'),
    ('A04', (), '', '', False,
     r'id=a4\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/My Files/Order$1 (copy);x.php'),
    ('A05', (), '', '', False,
     r'id=a5\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/conf/a=b.conf'),
    ('A06', (), '', '', False,
     r'id=a6\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/\xe0\xb8\x81\xe0\xb8\x82'),
    ('A07', (), '', '', False,
     r'id=a7\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/a\xe2\x80\xa8b'),
    ('A08', (), '', '', False,
     r'id=f-suid\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/\tsel=suid'),
    ('A09', (), '', '', False,
     r'id=g3-keys\ttemplate=rd-trust\tserves=T-030\tneeds=none\tset=t-homes-auth\tcap=64'),
    ('A10', (), '', '', False,
     r'id=a10\ttemplate=rd-trust\tserves=T-030\tneeds=c8\taccount=svc-app\tcap=64'),
    ('A11', (), '', '', False,
     r'id=a11\ttemplate=ip\tserves=T-040\tneeds=none\tobj=route'),
    ('A12', (), '', '', False,
     r'id=hist-1\ttemplate=rd-history\tserves=T-031\tneeds=c10\tset=h-all\tcap=256'),
    ('A13', (), '', '', False,
     r'id=a23456789012345678901234\ttemplate=fs-stat\tserves=T-014.b\tneeds=c8\tpath=/etc'),
    ('A14', (), '', '', False,
     r'id=g3-sshd\ttemplate=cfg-get\tserves=T-030\tneeds=none\tset=c-sshd\tdset=sshd'),
    ('A15', (), '', '', False,
     r'id=a15\ttemplate=fs-walk\tserves=T-014\tneeds=c8\tpath=/srv\tsel=since\tsince=2026-02-31T00:00:00Z'),
    ('A16', (), '', '', False,
     r'id=g2-acc\ttemplate=rd-access\tserves=T-020\tneeds=none\tset=c-authz\tcap=256'),
    ('A17', (), '', '', False,
     r'id=g2-log\ttemplate=cp-log\tserves=T-014\tneeds=c8\tpath=/srv/app/logs/access.log'),
    ('A21', (), '', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=3\nstep\tid=g2-suid.1\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/etc\tsel=suid\nstep\tid=g2-suid.2\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/opt\tsel=suid\nstep\tid=g2-suid.3\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid\n'),
    ('A22', (), '', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\tkit-fix=2\nstep\tid=g3-keys\ttemplate=rd-trust\tserves=T-030\tneeds=none\tset=t-homes-auth\tcap=64\n'),
    ('A23', (), '', '', False,
     r'id=a23\ttemplate=fs-list\tserves=T-021\tneeds=none\tpath=/var/tmp\tdepth=2'),
    ('A25', (), '', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=2\nstep\tid=g4-log.1\ttemplate=cp-log\tserves=T-014\tneeds=c8\tpath=/var/log/app.log\tskip=0\nstep\tid=g4-log.2\ttemplate=cp-log\tserves=T-014\tneeds=c8\tpath=/var/log/app.log\tskip=4096\n'),
    ('A26', (), '', '', False,
     r'id=a26\ttemplate=cfg-get\tserves=T-030\tneeds=none\tpath=/etc/ssh/sshd_config\tdset=sshd'),
    ('R01', (), 'F1', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public\r'),
    ('R02', (), 'F2', '', True,
     r'\xef\xbb\xbflha-spec/1\tstage=s2-1\tsteps=1\nstep\tid=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public\n'),
    ('R03', (), 'F3', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/a\0b'),
    ('R04', (), 'F4', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\nstep\tid=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public'),
    ('R05', (), 'S2', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tmode=fast'),
    ('R06', (), 'S2', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tpath=/etc'),
    ('R07', (), 'S4', '', False,
     r'id=g1-root\ttemplate=cat\tserves=T-014\tneeds=c8\tpath=/srv/app/public'),
    ('R08a', (('set', r'stage=s0'), ('set', r'mode=probe')), 'S4', '', False,
     r'id=r08\ttemplate=pkg-rpm\tserves=B-60\tneeds=none'),
    ('R08b', (('set', r'stage=s1'), ('set', r'mode=full')), 'S4', '', False,
     r'id=f-suid\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/\tsel=suid'),
    ('R09', (), 'S8', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=02'),
    ('R10', (), 'S8', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=+2'),
    ('R11', (), 'S8', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=4294967296'),
    ('R12a', (), 'S8', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=9'),
    ('R12b', (), 'S8', '', False,
     r'id=g3-keys\ttemplate=rd-trust\tserves=T-030\tneeds=none\tset=t-homes-auth\tcap=0'),
    ('R13', (), 'S12', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=\xe0\xb9\x92'),
    ('R14', (), 'S8', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=a[$(id)]'),
    ('R15', (), 'S8', '', False,
     r'id=a11\ttemplate=ip\tserves=T-040\tneeds=none\tobj=xfrm'),
    ('R16', (), 'S8', '', False,
     r'id=g1-since\ttemplate=fs-walk\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tsel=since\tsince=2026-10-04T00:00:00+07:00'),
    ('R17', (), 'S8', '', False,
     r'id=g1-since\ttemplate=fs-walk\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tsel=since\tsince=2026-13-01T00:00:00Z'),
    ('R18', (), 'S8', '', False,
     r'id=g1-since\ttemplate=fs-walk\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tsel=since\tsince=2026-10-04'),
    ('R19', (), 'S8', '', False,
     r'id=a10\ttemplate=rd-trust\tserves=T-030\tneeds=c8\taccount=svc-app;id\tcap=64'),
    ('R20', (), 'S8', '', False,
     r'id=a10\ttemplate=rd-trust\tserves=T-030\tneeds=c8\taccount=../root\tcap=64'),
    ('R21', (), 'S8', '', False,
     r'id=a10\ttemplate=rd-trust\tserves=T-030\tneeds=c8\taccount=-rf\tcap=64'),
    ('R22', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=srv/app/public'),
    ('R23', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/../../etc/shadow'),
    ('R24a', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv//app'),
    ('R24b', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/./public'),
    ('R25', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/'),
    ('R26', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/a\\b'),
    ('R27a', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/{a*204}/{a*204}/{a*204}/{a*204}/{a*204}'),
    ('R27b', (), 'S9', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/{a*256}'),
    ('R28', (), 'S10', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/proc/1/root/etc/passwd'),
    ('R29', (), 'S10', '', False,
     r'id=g2-log\ttemplate=cp-log\tserves=T-014\tneeds=c8\tpath=/etc/cron.d/job'),
    ('R30a', (), 'S12', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/a\x1bb'),
    ('R30b', (), 'S12', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/a\x7fb'),
    ('R30c', (), 'S12', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/a\x0cb'),
    ('R31', (), 'S1', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/a\tb'),
    ('R32a', (), 'S11', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath= /srv/app'),
    ('R32b', (), 'S11', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tdepth=4 '),
    ('R33', (), 'S11', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath='),
    ('R34', (), 'S1', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\t\tpath=/etc'),
    ('R35a', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=4\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\nstep\tid=r2\ttemplate=who\tserves=T-014\tneeds=none\nstep\tid=r3\ttemplate=who\tserves=T-014\tneeds=none\nstep\tid=r4\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R35b', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=2\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\nstep\tid=r2\ttemplate=who\tserves=T-014\tneeds=none\nstep\tid=r3\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R36a', (), 'S6', '', False,
     r'id=hist-1\ttemplate=rd-config\tserves=T-031\tneeds=none\tset=c-login\tcap=64'),
    ('R36b', (), 'S6', '', False,
     r'id=cfg-9\ttemplate=rd-config\tserves=T-031\tneeds=c10\tset=c-login\tcap=64'),
    ('R36c', (), 'S6', '', False,
     r'id=a10\ttemplate=rd-trust\tserves=T-030\tneeds=none\taccount=svc-app\tcap=64'),
    ('R37a', (), 'S5', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=check the upload dir\tneeds=c8\tpath=/srv/app/public'),
    ('R37b', (), 'S5', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=../T-014\tneeds=c8\tpath=/srv/app/public'),
    ('R38a', (), 'S3', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=2\nstep\tid=g1-root\ttemplate=who\tserves=T-014\tneeds=none\nstep\tid=g1-root\ttemplate=dmesg\tserves=T-014\tneeds=none\n'),
    ('R38b', (), 'S3', '', False,
     r'id=Up-List\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public'),
    ('R38c', (), 'S3', '', False,
     r'id=pre-clock\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public'),
    ('R38d', (), 'S3', '', False,
     r'id=a234567890123456789012345\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/srv/app/public'),
    ('R39a', (), 'S1', '', False,
     r'id=g1-root\ttemplate=fs-stat\tneeds=c8\tpath=/srv/app/public'),
    ('R39b', (), 'S1', '', False,
     r'template=fs-stat\tid=g1-root\tserves=T-014\tneeds=c8\tpath=/srv/app/public'),
    ('R39c', (), 'S2', '', False,
     r'id=g1-list\ttemplate=fs-list\tserves=T-014\tneeds=c8\tdepth=4\tpath=/srv/app/public'),
    ('R40a', (), 'F7', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\n# gap spec\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R40b', (), 'F7', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\n\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R40c', (), 'F7', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\n step\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R41a', (), 'F6', '', True,
     r'lha-spec/2\tstage=s2-1\tsteps=1\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R41b', (), 'F6', '', True,
     r'lha-spec/1\tstage=s1\tsteps=1\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R42a', (), 'S7', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\tpath=/etc\tset=p-cron'),
    ('R42b', (), 'S7', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=none'),
    ('R42c', (), 'S7', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=c8\taccount=svc-app'),
    ('R42d', (), 'S7', '', False,
     r'id=hist-1\ttemplate=rd-config\tserves=T-031\tneeds=c10\tset=s-never\tcap=64'),
    ('R43', (), 'S2', '', False,
     r'id=a11\ttemplate=ip\tserves=T-040\tneeds=none\tobj=route\tdepth=2'),
    ('R44', (), 'F5', '', False,
     r'id=r44\ttemplate=who\tserves=T-014\tneeds=none\tpath=/{a*4042}'),
    ('R45', (), 'S6', '', False,
     r'id=hist-1\ttemplate=rd-history\tserves=T-031\tneeds=C10\tset=h-all\tcap=256'),
    ('R52', (), 'S13', '', False,
     r'id=g1-since\ttemplate=fs-walk\tserves=T-014\tneeds=c8\tpath=/srv/app/public\tsel=since\tsince=2026-10-04T08:15:00Z'),
    ('R53a', (), 'S7', '', False,
     r'id=g2-acc\ttemplate=rd-access\tserves=T-020\tneeds=c8\tpath=/etc/sudoers\tcap=256'),
    ('R53b', (), 'S7', '', False,
     r'id=g2-acc\ttemplate=rd-access\tserves=T-020\tneeds=c8\taccount=svc-app\tcap=256'),
    ('R53c', (), 'S7', '', False,
     r'id=g2-acc\ttemplate=rd-access\tserves=T-020\tneeds=none\tset=c-mounts\tcap=256'),
    ('R54', (), 'S6', '', False,
     r'id=g2-log\ttemplate=cp-log\tserves=T-014\tneeds=none\tpath=/srv/app/conf/secrets.yml'),
    ('R55a', (), 'S6', '', False,
     r'id=hist-1\ttemplate=px-copy\tserves=B-15\tneeds=c10\tset=x-deleted-exe'),
    ('R55b', (('set', r'stage=s1'), ('set', r'mode=quick')), 'S4', '', False,
     r'id=hist-1\ttemplate=px-copy\tserves=B-15\tneeds=c8-c10\tset=x-deleted-exe'),
    ('R56a', (), 'S3', '', False,
     r'id=s0-proc\ttemplate=ps-short\tserves=B-12\tneeds=none'),
    ('R56b', (), 'S3', '', False,
     r'id=s0-x\ttemplate=ps-short\tserves=B-12\tneeds=none'),
    ('R56c', (), 'S2', '', False,
     r'id=r56\ttemplate=p-env\tserves=B-16\tneeds=none\tset=k-tcp'),
    ('R57a', (), 'S7', '', False,
     r'id=hist-1\ttemplate=rd-config\tserves=T-020\tneeds=c10\tset=c-authz\tcap=256'),
    ('R57b', (), 'S7', '', False,
     r'id=hist-1\ttemplate=rd-config\tserves=T-020\tneeds=c10\tset=c-fw\tcap=256'),
    ('R59a', (), 'S3', '', False,
     r'id=g2-suid.0\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid'),
    ('R59b', (), 'S3', '', False,
     r'id=g2-suid.01\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid'),
    ('R59c', (), 'S3', '', False,
     r'id=g2-suid.100\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid'),
    ('R59d', (), 'S3', '', False,
     r'id=g2-suid.\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid'),
    ('R59e', (), 'S3', '', False,
     r'id=g2.suid.1\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid'),
    ('R59f', (), 'S3', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=2\nstep\tid=g2-suid.1\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid\nstep\tid=g2-suid.3\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/opt\tsel=suid\n'),
    ('R59g', (), 'S3', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=2\nstep\tid=g2-suid\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid\nstep\tid=g2-suid.1\ttemplate=fs-walk\tserves=B-33\tneeds=c8\tpath=/opt\tsel=suid\n'),
    ('R59h', (), 'S3', '', False,
     r'id=g2-suid\ttemplate=fs-walk.1\tserves=B-33\tneeds=c8\tpath=/usr\tsel=suid'),
    ('R60a', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\tkit-fix=0\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R60b', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\tkit-fix=02\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R60c', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\tkit-fix=\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R60d', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\tkit-fix=1000\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R60e', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tkit-fix=2\tsteps=1\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R60f', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\tkit-fix=2\tkit-fix=2\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R60g', (), 'F6', '', True,
     r'lha-spec/1\tstage=s2-1\tsteps=1\tkit-fix=2\tx=1\nstep\tid=r1\ttemplate=who\tserves=T-014\tneeds=none\n'),
    ('R61a', (), '', 'S6', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=none\tpath=/srv/app/public'),
    ('R61b', (), '', 'S6', False,
     r'id=r61\ttemplate=fs-walk\tserves=T-021\tneeds=none\tpath=/var/tmp\tsel=since\tsince=2026-10-04T00:00:00Z'),
    ('R62a', (('drop', r'grant=C8'),), 'S6', '', False,
     r'id=g1-root\ttemplate=fs-stat\tserves=T-014\tneeds=none\tpath=/srv/app/public'),
    ('R62b', (('drop', r'grant=C8'),), 'S6', '', False,
     r'id=r61\ttemplate=fs-walk\tserves=T-021\tneeds=none\tpath=/var/tmp\tsel=since\tsince=2026-10-04T00:00:00Z'),
    ('R62c', (('drop', r'grant=C8'),), 'S6', '', False,
     r'id=a10\ttemplate=rd-trust\tserves=T-030\tneeds=c8\taccount=svc-app\tcap=64'),
    ('R63a', (), 'S6', '', False,
     r'id=r63\ttemplate=rd-persist\tserves=T-021\tneeds=none\tpath=/home/svc-app/job.service\tcap=64'),
    ('R63b', (), 'S6', '', False,
     r'id=r63\ttemplate=rd-trust\tserves=T-030\tneeds=none\tpath=/srv/app/keys/authorized\tcap=64'),
    ('R64a', (), '', 'S6', False,
     r'id=r63\ttemplate=rd-persist\tserves=T-021\tneeds=c8\tpath=/home/svc-app/job.service\tcap=64'),
    ('R64b', (), '', 'S6', False,
     r'id=g2-log\ttemplate=cp-log\tserves=T-014\tneeds=c8\tpath=/srv/app/public/uploads/x.php'),
    ('R65a', (), '', 'S6', False,
     r'id=r65\ttemplate=fs-stat\tserves=T-021\tneeds=none\tpath=/etc/cron.d/backup'),
    ('R65b', (('drop', r'grant=C8'),), 'S6', '', False,
     r'id=r65\ttemplate=fs-stat\tserves=T-021\tneeds=none\tpath=/etc/cron.d/backup'),
    ('R67', (), 'S10', '', False,
     r'id=r67\ttemplate=cfg-get\tserves=T-014\tneeds=c8\tpath=/srv/app/conf/site.conf\tdset=nginx'),
)

TICKET_ROWS = (
    ('A18a', '', (('replace', r'withhold=hist-1', r'withhold=hist-1\nwithhold=g1-list\nwithhold=g1-since'),)),
    ('A18b', '', (('drop', r'withhold=hist-1'),)),
    ('A18c', '', (('replace', r'expect-hostname=web01.example.test', r'expect-hostname=web_01.example.test'),)),
    ('A19', '', (('replace', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}', r'declared=preload:/srv/app/lib/a b.so {0*64}'),)),
    ('A20a', '', (('after', r'earlier=/root/lha/out-s0', r'history-of=svc-app'),)),
    ('A20b', '', (('replace', r'min-mem-avail-pct=10', r'min-mem-avail-pct=0'),)),
    ('A20c', '', (('replace', r'max-load-wait=900', r'max-load-wait=0'),)),
    ('A20d', '', (('replace', r'max-load-pct=80', r'max-load-pct=1000'),)),
    ('A20e', '', (('replace', r'max-load-wait=900', r'max-load-wait=1800'),)),
    ('A20f', '', (('replace', r'stop-load-pct=0', r'stop-load-pct=400'),)),
    ('A20g', '', (('replace', r'stop-mem-avail-pct=0', r'stop-mem-avail-pct=3'),)),
    ('A24', '', (('drop', r'grant=C8'), ('replace', r'preserve-since=2026-09-01T00:00:00Z', r'preserve-since=2026-11-01T00:00:00Z'), ('replace', r'gap-days=14', r'gap-days=30'), ('drop', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}'))),
    ('R46a', 'TK5', (('replace', r'host=web01', r'host=Web01'),)),
    ('R46b', 'TK5', (('replace', r'nonce=5b1e0c9a7f3d42e8a6c4b2d09e8f7a61', r'nonce=5b1e0c9a7f3d42e8a6c4b2d09e8f7a6'),)),
    ('R46c', 'TK5', (('replace', r'grant=C8', r'grant=C9'),)),
    ('R46d', 'TK5', (('replace', r'grant=C8', r'grant=C10:'),)),
    ('R46e', 'TK5', (('replace', r'kit-version=1.0.0', r'kit-version=1.0'),)),
    ('R46f', 'TK5', (('after', r'not-after=2026-12-25T03:00:00Z', r'clock-offset=3600'),)),
    ('R46g', 'TK6', (('replace', r'not-after=2026-12-25T03:00:00Z', r'not-after=2026-12-21T03:00:00Z'),)),
    ('R46h', 'TK6', (('replace', r'earlier=/root/lha/s0', r'earlier=/tmp/x'),)),
    ('R46i', 'TK4', (('replace', r'stage=s2-1', r'stage=s2-1\nstage=s2-1'),)),
    ('R46j', 'TK3', (('replace', r'stage=s2-1\nmode=gap', r'mode=gap\nstage=s2-1'),)),
    ('R46k', 'TK5', (('replace', r'declared=audit-halt:no', r'declared=audit-halt:maybe'),)),
    ('R46l', 'TK4', (('drop', r'declared=exec-audit:no'), ('drop', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}'))),
    ('R47', 'TK2', (('replace', r'gap-days=14', r'next-visit=2027-01-05T00:00:00Z'),)),
    ('R48a', 'TK4', (('replace', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}'),)),
    ('R48b', 'TK3', (('replace', r'declared=exec-audit:no\ndeclared=preload:/usr/lib64/libexample-monitor.so {0*64}', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}\ndeclared=exec-audit:no'),)),
    ('R48c', 'TK5', (('replace', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}', r'declared=preload:/usr/lib64/libexample-monitor.so {0*63}'),)),
    ('R48d', 'TK5', (('replace', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}', r'declared=preload:/usr/lib64/libexample-monitor.so ABCDEF{0*58}'),)),
    ('R48e', 'TK5', (('replace', r'declared=preload:/usr/lib64/libexample-monitor.so {0*64}', r'declared=preload:/usr/lib64/libexample-monitor.so  {0*64}'),)),
    ('R49a', 'TK5', (('replace', r'preserve-since=2026-09-01T00:00:00Z', r'preserve-since=2026-09-04T00:00:00Z'),)),
    ('R49b', 'TK5', (('replace', r'preserve-since=2026-09-01T00:00:00Z', r'preserve-since=2026-09-01T08:00:00Z'),)),
    ('R50a', 'TK5', (('replace', r'gap-days=14', r'gap-days=0'),)),
    ('R50b', 'TK5', (('replace', r'gap-days=14', r'gap-days=2027-01-05'),)),
    ('R50c', 'TK5', (('replace', r'max-preserve-starts=0', r'max-preserve-starts=61'),)),
    ('R50d', 'TK4', (('drop', r'max-timer-starts=194'),)),
    ('R50e', 'TK3', (('drop', r'withhold=hist-1'), ('after', r'declared=exec-audit:no', r'withhold=hist-1'))),
    ('R51', 'TK7', (('after', r'kit=85e6b149b8178fb6070b22caaf41945d5e35029a639060dd5f6ecc53d64f7dcb', r'kit2=8192630fa31881fbf7e1e64ff16ea7881077399cf6bd95bf0508cfc5a44c5016'),)),
    ('R58a', 'TK4', (('drop', r'max-load-pct=80'),)),
    ('R58b', 'TK4', (('drop', r'min-mem-avail-pct=10'),)),
    ('R58c', 'TK4', (('drop', r'max-load-wait=900'),)),
    ('R58d', 'TK4', (('drop', r'max-log-kib=262144'),)),
    ('R58e', 'TK4', (('drop', r'stop-load-pct=0'),)),
    ('R58f', 'TK4', (('drop', r'stop-mem-avail-pct=0'),)),
    ('R58g', 'TK4', (('replace', r'max-load-pct=80', r'max-load-pct=80\nmax-load-pct=80'),)),
    ('R58h', 'TK5', (('replace', r'max-load-pct=80', r'max-load-pct=9'),)),
    ('R58i', 'TK5', (('replace', r'max-load-pct=80', r'max-load-pct=1001'),)),
    ('R58j', 'TK5', (('replace', r'min-mem-avail-pct=10', r'min-mem-avail-pct=51'),)),
    ('R58k', 'TK6', (('replace', r'max-load-wait=900', r'max-load-wait=1801'),)),
    ('R58l', 'TK6', (('replace', r'stop-load-pct=0', r'stop-load-pct=80'),)),
    ('R58m', 'TK5', (('replace', r'stop-load-pct=0', r'stop-load-pct=10001'),)),
    ('R58n', 'TK6', (('replace', r'stop-mem-avail-pct=0', r'stop-mem-avail-pct=10'),)),
    ('R58o', 'TK6', (('replace', r'min-mem-avail-pct=10', r'min-mem-avail-pct=0'), ('replace', r'stop-mem-avail-pct=0', r'stop-mem-avail-pct=5'))),
    ('R58p', 'TK5', (('replace', r'max-load-pct=80', r'max-load-pct=80.5'),)),
    ('R58q', 'TK5', (('replace', r'max-log-kib=262144', r'max-log-kib=0'),)),
    ('R58r', 'TK3', (('drop', r'max-load-pct=80'), ('replace', r'earlier=/root/lha/out-s0', r'max-load-pct=80\nearlier=/root/lha/out-s0'))),
    ('R66', 'TK1', (('replace', r'format=lha-ticket/1', r'format=lha-ticket/2'),)),
)

# The spec of a ticket row, where it is not the sample spec.
TICKET_ROW_SPEC = {"A24": "A09"}


# Facts under which spec.py check accepts what the loader accepts (row A17).
LOG_FACT = ("log-location", "/srv/app/logs")


def decode(text: str) -> bytes:
    text = re.sub(r"\{(.)\*(\d+)\}", lambda m: m.group(1) * int(m.group(2)), text)
    out = re.sub(r"\\(x[0-9a-f]{2}|.)", lambda m: {"t": "\t", "n": "\n", "r": "\r", "0": "\0", "\\": "\\"}.get(m.group(1))
                 or chr(int(m.group(1)[1:], 16)), text)
    return out.encode("latin-1")


def _lines(text: str) -> list:
    return decode(text).decode("latin-1").split("\n")


def _changed(ticket: list, change: tuple) -> list:
    """The ticket's lines after one change; a line the change names has to stand there."""
    what, *args = change
    if what == "set":
        name = args[0].split("=")[0] + "="
        return [args[0] if ln.startswith(name) else ln for ln in ticket]
    old = _lines(args[0])
    at = next(i for i in range(len(ticket)) if ticket[i:i + len(old)] == old)
    if what == "drop":
        return ticket[:at] + ticket[at + len(old):]
    return ticket[:at] + (_lines(args[1]) if what == "replace" else old + _lines(args[1])) + ticket[at + len(old):]


def make(changes: tuple, spec: bytes, extra: dict = None) -> bytes:
    """The sample ticket with these changes, with the size and the hash of this spec."""
    ticket = SAMPLE_TICKET.strip("\n").split("\n")
    for change in changes:
        ticket = _changed(ticket, change)
    fixed = dict({"spec": hashlib.sha256(spec).hexdigest(), "spec-bytes": str(len(spec))}, **(extra or {}))
    return ("\n".join("%s=%s" % (k, fixed.get(k, v)) if eq else k for k, eq, v in (ln.partition("=") for ln in ticket)) + "\n").encode("latin-1")


def sample_spec() -> bytes:
    return decode(SAMPLE_SPEC.replace("\n", ""))


def cases(extra: dict = None) -> list:
    """Every row. extra: ticket values to put in every ticket, for example the kit hash of the kit under test."""
    out = []
    for ident, changes, rule, check, whole, body in STEP_ROWS:
        stage = next((c[1][6:] for c in changes if c[0] == "set" and c[1].startswith("stage=")), "s2-1")
        spec = decode(body) if whole else b"lha-spec/1\tstage=" + stage.encode() + b"\tsteps=1\nstep\t" + decode(body) + b"\n"
        out.append(Case(ident, "spec", make(changes, spec, extra), spec, rule, check))
    by_id = {c.id: c for c in out}
    for ident, rule, changes in TICKET_ROWS:
        spec = by_id[TICKET_ROW_SPEC[ident]].spec if ident in TICKET_ROW_SPEC else sample_spec()
        out.append(Case(ident, "ticket", make(changes, spec, extra), spec, rule, ""))
    return out


def fields(spec: bytes) -> list:
    """The plain reading of a spec, to compare a parser with: one list of (key, value) per step line."""
    return [[tuple(f.split(b"=", 1)) for f in ln.split(b"\t")[1:]] for ln in spec.split(b"\n")[1:-1]]


def write(folder: str, extra: dict = None) -> int:
    rows = cases(extra)
    with open(os.path.join(folder, "index.tsv"), "w", encoding="ascii") as fh:
        fh.write("id\twhat\tloader\tcheck\n")
        for c in rows:
            fh.write("%s\t%s\t%s\t%s\n" % (c.id, c.what, c.rule or "accept", c.check or c.rule or "accept"))
    for c in rows:
        os.mkdir(os.path.join(folder, c.id))
        parsed = b"".join(b"\t".join(k + b"=" + v for k, v in step) + b"\n" for step in fields(c.spec)) if not c.rule else b""
        for name, data in (("ticket", c.ticket), ("spec", c.spec), ("expect", (c.rule or "accept").encode() + b"\n" + parsed)):
            with open(os.path.join(folder, c.id, name), "wb") as fh:
                fh.write(data)
    return len(rows)


if __name__ == "__main__":
    print("%d cases" % write(sys.argv[1], dict(a.split("=", 1) for a in sys.argv[2:])))
