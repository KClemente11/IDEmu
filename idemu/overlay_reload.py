"""Apply development overlay changes to a running Evo guest."""
import base64
import gzip
import hashlib
import io
import json
import mmap
import posixpath
import re
import stat
import tarfile
import threading
import time
import uuid
from contextlib import ExitStack, suppress
from functools import lru_cache
from pathlib import Path

from . import guestfs, overlay
from .guestfs import shquote
from .qnxfs import q6r, qnx4

STAGING = '/fs/sda0/.idemu-overlay'


def _sda_reader(image, stack):
    disk = qnx4.R(image)
    stack.callback(disk.f.close)
    entries = dict(disk.walk())

    def read(rel):
        entry = entries.get('/repository/istep/' + rel)
        if entry:
            return _regular(entry['mode'], rel, lambda: disk.read(entry))
        return None

    return read


def _sdb_reader(image, stack):
    file = stack.enter_context(image.open('rb'))
    data = stack.enter_context(mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ))
    disk = q6r.Q6(image, data=data)

    @lru_cache(maxsize=None)
    def directory(path):
        if not path:
            inode = 1
        else:
            parent, name = posixpath.split(path)
            inode = directory(parent).get(name.encode('utf-8'))
            if inode is None or not stat.S_ISDIR(int(disk.inode(inode)['mode'], 8)):
                return {}
        return {name: inode for inode, name, _ in disk.ls(inode, long_names=True)}

    def read(rel):
        parent, name = posixpath.split('ro/' + rel)
        inode = directory(parent).get(name.encode('utf-8'))
        if inode is None:
            return None
        entry = disk.inode(inode)
        return _regular(int(entry['mode'], 8), rel,
                        lambda: disk.fdata(entry['size'], entry['_ptr'], entry['lv']))

    return read


def _regular(mode, rel, read):
    if not stat.S_ISREG(mode):
        raise ValueError('The built overlay path is not a regular file: ' + rel)
    return read(), stat.S_IMODE(mode)


def _fingerprint(file):
    if file is None:
        return None
    data, mode = file
    return hashlib.sha256(data).digest(), mode


def _live_path(which, rel):
    if which == 'sda':
        if any(overlay._under(rel, alias.rstrip('/')) for alias in overlay.RO_ALIASES):
            return False
        if not rel.startswith(('opt/hmi/', 'var/opt/hmi/')):
            return False
        if any(len(part.encode('utf-8')) > overlay.QNX4_NAME_MAX for part in rel.split('/')):
            return False
    return not any(ord(char) < 32 or ord(char) == 127 for char in rel)


def _checked(guest, command, message):
    rc, out = guest.run(command)
    if rc:
        detail = out.decode('utf-8', 'replace').strip()
        raise guestfs.GuestError(f'{message} ({rc})' + (f': {detail}' if detail else ''))


def _upload(guest, data, remote, progress):
    """Send a printable archive and verify the payload in the guest."""
    compressed = gzip.compress(data, compresslevel=1)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz', compresslevel=1) as archive:
        payload = tarfile.TarInfo('payload.gz')
        payload.size = len(compressed)
        archive.addfile(payload, io.BytesIO(compressed))
    archive = shquote(remote + '.uue')
    encoded = base64.encodebytes(buffer.getvalue()).decode('ascii').splitlines()
    lines = ['begin-base64 644 archive.tar.gz', *encoded, '====']
    _checked(guest, f': > {archive}', 'Could not create the overlay archive')
    for offset in range(0, len(lines), 32):
        batch = [f"print -r -- '{line}'" for line in lines[offset:offset + 32]]
        script = ['{'] + [line + ' &&' for line in batch[:-1]] + [batch[-1], f'}} >> {archive}']
        rc, _ = guest.run_lines(script, wait_for_echo=True)
        if rc:
            raise guestfs.GuestError('Could not transfer the overlay archive.')
        progress(min(offset + len(batch), len(lines)), len(lines))
    gz = shquote(remote + '.gz')
    _checked(guest, f'bsdtar -xOf {archive} payload.gz > {gz} && gzip -dc {gz} > {shquote(remote)}',
             'Could not verify the overlay archive')


class OverlayReload:
    def __init__(self, runtime):
        self.runtime = runtime
        self.lock = threading.Lock()
        self.applied = {}
        self.restart_pending = False
        self.progress = None
        self.started_at = None

    def status(self):
        progress = self.progress
        if progress is not None:
            started_at, details = progress
            return dict(details, elapsed_s=time.monotonic() - started_at)
        return None

    def _report(self, phase, **details):
        self.progress = self.started_at, dict(phase=phase, **details)

    def plan(self):
        """Compare against the boot images and the changes made in this run."""
        env = self.runtime.env_dir
        ignored = sum(len(paths) for paths in overlay.deletions(env).values())
        manifest = Path(env, 'build.json')
        built = json.loads(manifest.read_text(encoding='utf-8')).get('overlay', {}) if manifest.is_file() else {}
        changes = []
        for which, reader in (('sda', _sda_reader), ('sdb', _sdb_reader)):
            files = dict(overlay.files(env, which))
            ignored += len(set(built.get(which, ())) - files.keys())
            names = files.keys() | {rel for disk, rel in self.applied if disk == which}
            if not names:
                continue
            with ExitStack() as stack:
                baseline = reader(Path(self.runtime.img, which + '.img'), stack)
                for rel in sorted(names):
                    if not _live_path(which, rel):
                        ignored += 1
                        continue
                    key = (which, rel)
                    original = baseline(rel)
                    initial = _fingerprint(original)
                    if rel in files:
                        data = Path(files[rel]).read_bytes()
                        mode = 0o755 if data.startswith((b'\x7fELF', b'#!')) else 0o644
                        desired = (data, mode)
                    else:
                        desired = original
                    fingerprint = _fingerprint(desired)
                    if fingerprint != self.applied.get(key, initial):
                        changes.append((key, desired, fingerprint, initial))
        return changes, ignored

    def apply(self):
        self.started_at = time.monotonic()
        self._report('checking')
        try:
            return self._apply()
        finally:
            self.progress = None

    def _apply(self):
        changes, ignored = self.plan()
        if not changes and not self.restart_pending:
            return {'updated': 0, 'restarted': False, 'rebuild_required': ignored}
        runtime = self.runtime
        mux = runtime.mux
        if runtime.stop_ev.is_set() or mux is None or not mux.up:
            raise guestfs.GuestError('The guest console is unavailable.')
        with guestfs.GuestSession(mux.path, lock=not runtime.native) as guest:
            self._apply_files(guest, changes)
            self._report('restarting')
            self._restart(guest)
            self.restart_pending = False
        return {'updated': len(changes), 'restarted': True, 'rebuild_required': ignored}

    def _apply_files(self, guest, changes):
        if not changes:
            return
        uploads = [(key, desired) for key, desired, fingerprint, initial in changes
                   if desired is not None and (key[0] == 'sda' or fingerprint != initial)]
        _checked(guest, f'mkdir -p {STAGING}', 'Could not create guest overlay staging')
        staged = {}
        try:
            for index, (key, (data, mode)) in enumerate(uploads, start=1):
                self._check_running()
                temporary = f'{STAGING}/tmp-{uuid.uuid4().hex}'
                staged[key] = temporary
                def report_file(done, total):
                    self._report('transferring', file=posixpath.basename(key[1]), index=index,
                                 count=len(uploads), file_pct=100 * done // total)
                report_file(0, 1)
                _upload(guest, data, temporary, report_file)
                _checked(guest, f'chmod {mode:o} {temporary}', f'Could not set permissions for {key[1]}')
            self._report('applying')
            for key, desired, fingerprint, initial in changes:
                self._check_running()
                self._publish(guest, key, staged.get(key), fingerprint, initial)
        finally:
            for path in staged.values():
                with suppress(OSError, guestfs.GuestError):
                    guest.run(f'rm -f {path} {path}.gz {path}.uue')

    def _check_running(self):
        if self.runtime.stop_ev.is_set():
            raise guestfs.GuestError('The environment stopped during overlay reload.')

    def _publish(self, guest, key, temporary, fingerprint, initial):
        which, rel = key
        target = '/' + (overlay.ISTEP_GUEST if which == 'sda' else overlay.SDB_GUEST) + rel
        target_q = shquote(target)
        if which == 'sdb':
            # The QNX6 disk stays read-only. A path-manager link makes the
            # writable copy visible through both of the HMI's ro aliases.
            backing = f'{STAGING}/{hashlib.sha256(rel.encode()).hexdigest()[:40]}'
            output_q = shquote(backing)
        else:
            output_q = target_q
        self.restart_pending = True
        # Keep the entry dirty if a rename or link creation succeeds but
        # its console response is interrupted.
        self.applied[key] = False
        if temporary is None:
            if which == 'sda':
                _checked(guest, f'rm -f {target_q}', f'Could not revert {target}')
            else:
                _checked(guest, f'(test ! -L {target_q} || rm -f {target_q}) && rm -f {output_q}',
                         f'Could not revert {target}')
            self.applied.pop(key, None)
            return

        if which == 'sda':
            parent = shquote(posixpath.dirname(target))
            _checked(guest, f'mkdir -p {parent}', f'Could not create the parent of {target}')
        _checked(guest, f'test ! -d {output_q} && mv -f {temporary} {output_q}', f'Could not publish {target}')
        if which == 'sdb':
            _checked(guest, f'test -L {target_q} || ln -sP {output_q} {target_q}', f'Could not redirect {target}')
        if fingerprint == initial:
            self.applied.pop(key, None)
        else:
            self.applied[key] = fingerprint

    def _restart(self, guest):
        rc, out = guest.run('pidin ar | grep HmiMain3D')
        old_pid = re.search(rb'^\s*(\d+)\s+/opt/hmi/bin/HmiMain3D\b', out, re.M) if rc == 0 else None
        if old_pid:
            _checked(guest, f'kill -TERM {int(old_pid[1])}', 'Could not stop HmiMain3D')
        frame = self.runtime.frame_seq()
        deadline = time.monotonic() + 90
        while not self.runtime.stop_ev.wait(0.5) and time.monotonic() < deadline:
            if self.runtime.frame_seq() > frame + 2:
                return
        raise guestfs.GuestError('The HMI did not draw new frames after restarting.')
