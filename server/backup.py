"""Backups and retention for the server data directory.

A workspace is one folder under EP_DATA, so a whole-workspace backup is a
consistent snapshot of policies, runs, users and (when included) the engine
review queue and approved-answer memory.

Usage:
  python3 -m server.backup backup  [--data DIR] [--dest DIR] [--keep N]
  python3 -m server.backup list    [--dest DIR]
  python3 -m server.backup restore ARCHIVE [--data DIR]
  python3 -m server.backup prune   [--data DIR] [--days N] [--dry-run]

Restoring into a non-empty data directory is refused unless --force is given,
because a half-merged restore is worse than no restore.
"""
import argparse
import hashlib
import hmac
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import uuid

SKIP_DIRS = {"backups"}


def _data_root():
    return os.environ.get("EP_DATA", os.path.join("data", "server"))


def _default_dest(data_root):
    return os.path.join(data_root, "backups")


def _engine_home():
    try:
        from modules.cybersecurity.cli import HOME
        return HOME
    except Exception:
        return None


def snapshot(data_root=None, dest_dir=None, keep=None, engine_home=None, now=None):
    """Write one tar.gz snapshot and prune old ones. Returns the archive path."""
    data_root = os.path.abspath(data_root or _data_root())
    dest_dir = os.path.abspath(dest_dir or _default_dest(data_root))
    keep = int(keep if keep is not None else os.environ.get("EP_BACKUP_KEEP", "7"))
    if not os.path.isdir(data_root):
        raise SystemExit("data directory does not exist: " + data_root)
    os.makedirs(dest_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now or time.time()))
    path = os.path.join(dest_dir, "ep-backup-%s-%s.tar.gz" % (stamp, uuid.uuid4().hex[:6]))
    tmp = path + ".part"

    def skip(tarinfo):
        base = os.path.basename(tarinfo.name)
        return None if base in SKIP_DIRS else tarinfo

    inside = os.path.realpath(dest_dir)
    with tarfile.open(tmp, "w:gz") as tar:
        for name in sorted(os.listdir(data_root)):
            if name in SKIP_DIRS:
                continue
            entry = os.path.join(data_root, name)
            if os.path.realpath(entry) == inside:
                continue  # never snapshot the archive directory into itself
            tar.add(entry, arcname=name, filter=skip)
        home = engine_home if engine_home is not None else _engine_home()
        if home and os.path.isdir(home):
            tar.add(home, arcname="engine")
        manifest = {"created": time.time(), "data_root": data_root,
                    "engine_home": home if home and os.path.isdir(home) else None}
        raw = json.dumps(manifest, indent=1).encode()
        info = tarfile.TarInfo("BACKUP.json")
        info.size = len(raw)
        info.mtime = int(time.time())
        import io
        tar.addfile(info, io.BytesIO(raw))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    # A sidecar checksum lets a restore drill or an off-host copy verify that
    # the archive was not truncated or altered after it was written.
    with open(path + ".sha256", "w", encoding="utf-8") as f:
        f.write(sha256_file(path) + "  " + os.path.basename(path) + "\n")
    os.chmod(path + ".sha256", 0o600)
    prune(dest_dir, keep)
    return path


def archives(dest_dir=None, data_root=None):
    dest_dir = dest_dir or _default_dest(_data_root() if data_root is None else data_root)
    if not os.path.isdir(dest_dir):
        return []
    out = [os.path.join(dest_dir, n) for n in os.listdir(dest_dir)
           if n.startswith("ep-backup-") and n.endswith(".tar.gz")]
    return sorted(out)


def prune(dest_dir=None, keep=7, data_root=None):
    """Keep the newest `keep` archives. Returns the paths removed."""
    keep = max(1, int(keep))
    found = archives(dest_dir, data_root)
    removed = []
    for path in found[:-keep] if len(found) > keep else []:
        try:
            os.remove(path)
            removed.append(path)
        except OSError:
            pass
        try:
            os.remove(path + ".sha256")
        except OSError:
            pass
    return removed


def _inside(path, root):
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check(archive):
    """Validate an archive without writing anything. Used by restore drills."""
    if not os.path.isfile(archive):
        raise SystemExit("archive not found: " + archive)
    digest = sha256_file(archive)
    checksum_path = archive + ".sha256"
    checksum_ok = True
    if os.path.isfile(checksum_path):
        try:
            recorded = open(checksum_path, encoding="utf-8").read().split()[0]
            checksum_ok = hmac.compare_digest(recorded, digest)
        except (OSError, IndexError, ValueError):
            checksum_ok = False
    with tarfile.open(archive, "r:gz") as tar:
        members = tar.getmembers()
        for m in members:
            if m.name.startswith("/") or ".." in m.name.split("/"):
                raise SystemExit("unsafe path in archive: " + m.name)
            if m.issym() or m.islnk():
                raise SystemExit("link in archive: " + m.name)
        files = [m for m in members if m.isfile()]
        manifest = {}
        try:
            raw = tar.extractfile("BACKUP.json")
            if raw:
                manifest = json.loads(raw.read().decode("utf-8"))
        except (KeyError, ValueError):
            manifest = {}
    return {"ok": True, "files": len(files), "bytes": sum(m.size for m in files),
            "created": manifest.get("created"), "has_manifest": bool(manifest),
            "sha256": digest, "checksum_ok": checksum_ok}


def drill(archive, data_root=None):
    """Extract an archive into a temporary directory and validate it.

    This is a non-destructive restore drill: nothing in the live data directory
    is changed. It returns the same report as ``check`` plus ``drill: True``.
    """
    report = check(archive)
    if not report.get("checksum_ok", True):
        raise SystemExit("backup checksum mismatch: " + archive)
    with tarfile.open(archive, "r:gz") as tar:
        with tempfile.TemporaryDirectory(prefix="ep-restore-drill-") as staging:
            for member in tar.getmembers():
                name = member.name
                if name.startswith("/") or ".." in name.split("/"):
                    raise SystemExit("unsafe path in archive: " + name)
                if member.issym() or member.islnk():
                    raise SystemExit("link in archive: " + name)
            tar.extractall(staging)
            extracted = []
            for base, _, names in os.walk(staging):
                extracted.extend(names)
            if not extracted:
                raise SystemExit("backup drill found no files: " + archive)
    report["drill"] = True
    report["drill_ok"] = True
    return report


def offhost_drill(archive, dest_dir=None, data_root=None, keep=None):
    """Copy one snapshot to an off-host directory and drill that copy.

    The destination is expected to be a separate host, mount or object-store
    mount.  Copying and verifying the checksum there catches lost sidecars and
    truncated transfers, not just a good archive on the original disk.
    """
    archive = os.path.abspath(archive)
    dest_dir = os.path.abspath(dest_dir or os.environ.get("EP_BACKUP_OFFHOST_DIR") or "")
    if not dest_dir:
        raise SystemExit("off-host drill needs a destination directory")
    if data_root and _inside(dest_dir, data_root):
        raise SystemExit("off-host destination must be outside the data directory")
    sidecar = archive + ".sha256"
    if not os.path.isfile(sidecar):
        raise SystemExit("off-host drill needs a checksum sidecar: " + sidecar)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(archive))
    tmp = dest + ".part"
    shutil.copyfile(archive, tmp)
    os.chmod(tmp, 0o600)
    os.replace(tmp, dest)
    shutil.copyfile(sidecar, dest + ".sha256")
    os.chmod(dest + ".sha256", 0o600)
    report = drill(dest, data_root)
    report.update({"offhost": True, "offhost_path": dest, "source": archive})
    if keep is not None:
        prune(dest_dir, keep)
    return report


def offhost_drill_latest(data_root=None, dest_dir=None, offhost_dir=None, keep=None):
    """Drill the newest local snapshot at the configured off-host destination."""
    found = archives(dest_dir, data_root)
    if not found:
        raise SystemExit("no backups to drill")
    return offhost_drill(found[-1], offhost_dir, data_root, keep)


def latest_backup_age(data_root=None, dest_dir=None):
    """Seconds since the newest backup, or None when no backup exists."""
    found = archives(dest_dir, data_root)
    if not found:
        return None
    return max(0.0, time.time() - os.path.getmtime(found[-1]))


def restore(archive, data_root=None, force=False):
    """Unpack a snapshot. Refuses a non-empty target unless force=True."""
    data_root = os.path.abspath(data_root or _data_root())
    target = os.path.abspath(data_root)
    if not os.path.isfile(archive):
        raise SystemExit("archive not found: " + archive)
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            name = member.name
            if name.startswith("/") or ".." in name.split("/"):
                raise SystemExit("refusing unsafe path in archive: " + name)
            if member.issym() or member.islnk():
                raise SystemExit("refusing link in archive: " + name)
        existing = os.listdir(target) if os.path.isdir(target) else []
        existing = [n for n in existing if n != "backups"]
        if existing and not force:
            raise SystemExit("refusing to restore into non-empty %s (pass --force)" % target)
        os.makedirs(target, exist_ok=True)
        staging = target + ".restore-" + uuid.uuid4().hex[:8]
        os.makedirs(staging)
        try:
            tar.extractall(staging)
            engine = os.path.join(staging, "engine")
            if os.path.isdir(engine):
                home = _engine_home()
                if home:
                    if os.path.isdir(home) and os.listdir(home):
                        if not force:
                            raise SystemExit("refusing to overwrite engine state in %s" % home)
                        shutil.rmtree(home)
                    os.makedirs(os.path.dirname(home) or ".", exist_ok=True)
                    shutil.move(engine, home)
            for name in os.listdir(staging):
                if name == "engine":
                    continue
                src = os.path.join(staging, name)
                dst = os.path.join(target, name)
                if os.path.isdir(dst):
                    shutil.rmtree(dst)
                elif os.path.exists(dst):
                    os.remove(dst)
                shutil.move(src, dst)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return target


def purge_old_runs(data_root=None, days=None, dry_run=False):
    """Delete run folders older than `days`. Returns [(tenant, run_id)]."""
    data_root = os.path.abspath(data_root or _data_root())
    days = int(days if days is not None else os.environ.get("EP_RETENTION_DAYS", "0") or 0)
    if days <= 0:
        return []
    cutoff = time.time() - days * 86400
    removed = []
    tenants = os.path.join(data_root, "tenants")
    if not os.path.isdir(tenants):
        return removed
    for tenant in sorted(os.listdir(tenants)):
        rd = os.path.join(tenants, tenant, "runs")
        if not os.path.isdir(rd):
            continue
        for run_id in sorted(os.listdir(rd)):
            rp = os.path.join(rd, run_id)
            if not os.path.isdir(rp):
                continue
            newest = 0.0
            for base, _, names in os.walk(rp):
                for n in names:
                    try:
                        newest = max(newest, os.path.getmtime(os.path.join(base, n)))
                    except OSError:
                        pass
            if newest and newest < cutoff:
                removed.append((tenant, run_id))
                if not dry_run:
                    shutil.rmtree(rp, ignore_errors=True)
    return removed


def main(argv=None):
    ap = argparse.ArgumentParser(prog="server.backup")
    ap.add_argument("command", choices=["backup", "list", "restore", "prune", "check", "drill", "offhost-drill", "verify"])
    ap.add_argument("archive", nargs="?")
    ap.add_argument("--data", default=None)
    ap.add_argument("--dest", default=None)
    ap.add_argument("--keep", type=int, default=None)
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--offhost", default=None)
    a = ap.parse_args(argv)
    if a.command == "backup":
        print(snapshot(a.data, a.dest, a.keep))
    elif a.command == "list":
        for p in archives(a.dest, a.data):
            size = os.path.getsize(p)
            print("%s  %.1f KiB" % (p, size / 1024.0))
    elif a.command == "restore":
        if not a.archive:
            raise SystemExit("restore needs an archive path")
        print(json.dumps(check(a.archive)))
        print("restored into " + restore(a.archive, a.data, a.force))
    elif a.command in ("check", "verify"):
        if not a.archive:
            raise SystemExit("check needs an archive path")
        print(json.dumps(check(a.archive)))
    elif a.command == "drill":
        if not a.archive:
            raise SystemExit("drill needs an archive path")
        print(json.dumps(drill(a.archive, a.data)))
    elif a.command == "offhost-drill":
        if not a.archive:
            raise SystemExit("offhost-drill needs an archive path")
        print(json.dumps(offhost_drill(a.archive, a.offhost or a.dest,
                                       a.data, a.keep)))
    else:
        for tenant, run_id in purge_old_runs(a.data, a.days, a.dry_run):
            print(("would delete " if a.dry_run else "deleted ") + tenant + "/" + run_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
