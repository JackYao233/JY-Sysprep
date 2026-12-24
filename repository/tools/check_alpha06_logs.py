"""Isolated temporary-file contracts. Never import or run the application."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

ROOT = Path(__file__).absolute().parents[1]


def definitions(relative, namespace):
    path = ROOT / relative
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    exec(compile(tree, str(path), "exec"), namespace)
    return namespace


def check():
    with tempfile.TemporaryDirectory(prefix="log-check-", dir=str(ROOT / "build")) as temp:
        base = Path(temp)
        desktop, logs = base / "Desktop", base / "ProgramData/Logs"
        app = desktop / "JY Sysprep Logs"
        app.mkdir(parents=True)
        legacy = app / "jy_sysprep_20261028_120000.log"
        legacy.write_bytes(b"original diagnostic content\x00\xff")
        unrelated = app / "notes.txt"
        unrelated.write_bytes(b"keep me")
        setup = desktop / "SysprepLogs_ab12" / "Sysprep/Panther/setupact.log"
        setup.parent.mkdir(parents=True)
        setup.write_bytes(b"setup diagnostics")
        ns = definitions("sysprep/log_migration.py", dict(Path=Path, hashlib=hashlib, re=re,
                         shutil=shutil, tempfile=tempfile, log_directory=lambda: logs,
                         desktop_directories=lambda: [desktop]))
        result = ns["migrate_desktop_logs"]()
        assert result["moved"] == 2 and not result["failures"]
        archive = Path(result["archive"])
        assert (archive / "0/JY Sysprep Logs" / legacy.name).read_bytes() == b"original diagnostic content\x00\xff"
        assert (archive / "0/SysprepLogs_ab12/Sysprep/Panther/setupact.log").read_bytes() == b"setup diagnostics"
        assert not legacy.exists() and not setup.exists()
        assert unrelated.read_bytes() == b"keep me"
        assert not (desktop / "SysprepLogs_ab12").exists()
        assert ns["migrate_desktop_logs"]()["moved"] == 0

        # Simulate an unavailable archive destination; never delete the source.
        legacy.write_bytes(b"retain on failure")
        blocked = base / "blocked"
        blocked.write_bytes(b"not a directory")
        result = ns["migrate_desktop_logs"]([desktop], blocked)
        assert result["failures"] == [str(legacy)]
        assert legacy.read_bytes() == b"retain on failure"

        # Model a reparse point without needing symlink privileges on the host.
        original_linked = ns["_linked"]
        ns["_linked"] = lambda path: path == app or original_linked(path)
        assert ns["migrate_desktop_logs"]()["moved"] == 0
        assert legacy.exists()
        ns["_linked"] = original_linked

        # Collection uses the common log root and copies only fixture logs.
        class QuietLogger:
            def warning(self, *args): pass
            def info(self, *args): pass
        windows = base / "Windows"
        source = windows / "System32/Sysprep/Panther/setupact.log"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"keep Windows original")
        collector = definitions("sysprep/log_collector.py", dict(Path=Path, shutil=shutil,
                                tempfile=tempfile, logger=QuietLogger(),
                                log_directory=lambda: logs, windows_directory=lambda: windows))
        destination = Path(collector["collect_sysprep_logs"]())
        assert destination.parent == logs
        assert source.read_bytes() == (destination / "Sysprep/Panther/setupact.log").read_bytes()

    report = dict(legacyLogsArchivedAndVerified=True, unrelatedFilesPreserved=True,
                  archiveFailurePreservesSource=True, reparsePointSkipped=True,
                  windowsOriginalLogsPreserved=True, commonCollectionRootVerified=True,
                  applicationImported=False, windowsApiCalled=False,
                  sysprepExecuted=False, subprocessStarted=False)
    (ROOT / "docs/ALPHA-0.6-LOG-CHECK.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    check()
