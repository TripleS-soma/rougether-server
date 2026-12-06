"""원본 운영 JAR를 보존하면서 Spring에서 읽을 관리자 템플릿과 CSS를 준비한다."""
import argparse
import hashlib
import io
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

BLUE = '2d0f2b7b33cd00ad7201ae2a7504f9c94c363374e915a27f900bbeeb0a92677b'
CANDIDATE = 'ac477b3f563bf450b6bd8137d83fd532f36a43e0d7aa217f4ab6981338e4dd9f'
ROOT = 'BOOT-INF/classes/'
RESOURCES = {'static/css/admin.css', 'templates/bug-reports.html'}


def digest(path):
    hasher = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            hasher.update(block)
    return hasher.hexdigest()


def assemble(blue, candidate, target):
    if digest(blue) != BLUE or digest(candidate) != CANDIDATE:
        raise ValueError('검증된 운영 JAR 및 CI 산출물이 필요합니다')
    with ZipFile(blue) as old, ZipFile(candidate) as ci:
        files = {name[len(ROOT):]:old.read(name) for name in old.namelist()
                 if name.startswith(ROOT+'templates/') and not name.endswith('/')}
        for name in RESOURCES:
            files[name] = ci.read(ROOT+name)
        if not files.get('templates/login.html'):
            raise ValueError('기존 관리자 로그인 템플릿이 없습니다')
    buffer=io.BytesIO()
    with ZipFile(buffer,'w') as package:
        for name,content in sorted(files.items()):
            info=ZipInfo(name)
            info.external_attr=0o100444 << 16
            package.writestr(info,content,compress_type=ZIP_DEFLATED)
    with ZipFile(buffer) as package:
        if set(package.namelist())!=set(files) or any(package.read(n)!=v for n,v in files.items()):
            raise ValueError('화면 패키지 검증 실패')
    with target.open('xb') as f:
        f.write(buffer.getvalue())
    return digest(target)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('blue','candidate','target'):
        parser.add_argument(key,type=Path)
    args=parser.parse_args()
    print(assemble(args.blue,args.candidate,args.target))
