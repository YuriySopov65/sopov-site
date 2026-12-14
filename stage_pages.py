"""Create the GitHub Pages artifact from one of two independently pinned archives."""
import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from stat import S_ISLNK
from tarfile import TarInfo, open as open_tar
from zipfile import ZipFile

ARCHIVES = {
    'release': ('pages-upload.zip', '9edc379c58e6c4dce9c3231f81ba89c42602ddb8460be7d70110e70472db5fc7', 29),
    'rollback': ('rollback-current-site.zip', '8a72fb0364a3fc70118b5d90da5e2a67a1d1e80307e1f1b497b4dc2ea997f153', 9),
}


def stage(kind, archive, tar_path):
    _, pin, expected_count = ARCHIVES[kind]
    raw = archive.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError(f'Wrong SHA-256 for {kind}')
    with ZipFile(BytesIO(raw)) as package:
        records = package.infolist()
        names = {record.filename for record in records}
        if len(names) != expected_count or len(records) != expected_count:
            raise ValueError('Unexpected archive inventory')
        if not {'index.html', 'CNAME', '.nojekyll'}.issubset(names):
            raise ValueError('Missing a public root file')
        for record in records:
            name = record.filename
            path = PurePosixPath(name)
            if (record.is_dir() or path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name
                    or S_ISLNK(record.external_attr >> 16)
                    or (path.suffix not in {'.html', '.css', '.png'} and name not in {'CNAME', '.nojekyll'})):
                raise ValueError(f'Unexpected public path: {name}')
        if package.read('CNAME').strip() != b'sopov-tolead.ru' or package.read('.nojekyll'):
            raise ValueError('Wrong public domain markers')
        with open_tar(tar_path, 'x') as artifact:
            for name in sorted(names):
                body = package.read(name)
                info = TarInfo('./' + name)
                info.size = len(body)
                artifact.addfile(info, BytesIO(body))
        with open_tar(tar_path) as artifact:
            if len(artifact.getmembers()) != expected_count or any(
                    artifact.extractfile('./' + name).read() != package.read(name) for name in names):
                raise ValueError('Artifact readback differs from approved files')
    print(f'{kind}: {expected_count} files, ZIP SHA-256 {pin}')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('mode', choices=ARCHIVES)
    cli.add_argument('payload_dir', type=Path)
    cli.add_argument('artifact', type=Path)
    args = cli.parse_args()
    stage(args.mode, args.payload_dir / ARCHIVES[args.mode][0], args.artifact)
