"""AST-only functions, dummy files and fake registry/processes. No OS actions."""
import ast
import builtins
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
from xml.etree import ElementTree as ET

ROOT = Path(__file__).absolute().parents[1]


def definitions(relative, namespace):
    tree = ast.parse((ROOT / relative).read_text(encoding='utf-8-sig'))
    tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Assign))]
    exec(compile(tree, relative, 'exec'), namespace)
    return namespace


class Registry:
    HKEY_LOCAL_MACHINE = 1
    KEY_QUERY_VALUE, KEY_SET_VALUE, REG_SZ, REG_EXPAND_SZ = 1, 2, 1, 2
    STOCK_RESPECIALIZE = r'Sysprep\sysprep.exe /respecialize /quiet'
    def __init__(self, value=r'oobe\windeploy.exe', respecialize=STOCK_RESPECIALIZE):
        self.value = (value, self.REG_SZ)
        self.respecialize = None if respecialize is None else (respecialize, self.REG_SZ)
        self.writes = []
        self.respecialize_writes = []
        self.corrupt_once = False
    def OpenKey(self, *args):
        assert args == (1, r'SYSTEM\Setup', 0, 3)
        return self
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def QueryValueEx(self, key, name):
        if name == 'RespecializeCmdLine':
            if self.respecialize is None:
                raise FileNotFoundError(name)
            return self.respecialize
        assert name == 'CmdLine'
        if self.corrupt_once and self.writes:
            self.corrupt_once = False
            return ('fixture verification failure', 1)
        return self.value
    def SetValueEx(self, key, name, reserved, kind, value):
        assert kind == 1
        if name == 'RespecializeCmdLine':
            self.respecialize = (value, kind)
            self.respecialize_writes.append(value)
            return
        assert name == 'CmdLine'
        self.value = (value, kind)
        self.writes.append(value)


def check():
    env = definitions('sysprep/setup_background_early.py', dict(Path=Path, re=re, ET=ET,
                      os=os, json=json, hashlib=hashlib, subprocess=SimpleNamespace(list2cmdline=subprocess.list2cmdline)))
    assert env['native_entry'](r'oobe\windeploy.exe', Path(r'C:\Windows'))
    assert env['native_entry'](r'C:\Windows\system32\oobe\windeploy.exe', Path(r'C:\Windows'))
    assert env['native_entry'](r'"%SystemRoot%\System32\oobe\windeploy.exe"', Path(r'C:\Windows'))
    for value in (r'C:\other\windeploy.exe', r'oobe\windeploy.exe /arg', r'oobe\windeploy.exe & anything'):
        assert not env['native_entry'](value, Path(r'C:\Windows'))
    with tempfile.TemporaryDirectory(dir=str(ROOT / 'build'), prefix='early-entry-check-') as temp:
        windows = Path(temp) / 'Windows'
        folder = windows / 'Setup/JY Sysprep/Background' / ('a' * 32)
        folder.mkdir(parents=True)
        entry_data = b'MZ fixture only; not executable'
        (folder / 'entry.exe').write_bytes(entry_data)
        (folder / 'settings.json').write_text(json.dumps(dict(entryKind='native-gui-v1',
                                               entrySha256=hashlib.sha256(entry_data).hexdigest())))
        (folder / 'display.exe').write_bytes(b'not executable; fixture only')
        native = windows / 'System32/oobe/windeploy.exe'
        native.parent.mkdir(parents=True)
        native.write_bytes(b'not executable; fixture only')
        answer = Path(temp) / 'answer.xml'
        def xml(*names, legacy=None):
            root = ET.Element('unattend', xmlns='urn:schemas-microsoft-com:unattend')
            for name in names:
                root.append(ET.Comment(' JY deployment background: {} '.format(name)))
            settings = ET.SubElement(root, 'settings', {'pass': 'specialize'})
            if legacy:
                component = ET.SubElement(settings, 'component', name='Microsoft-Windows-Deployment')
                item = ET.SubElement(ET.SubElement(component, 'RunSynchronous'), 'RunSynchronousCommand')
                ET.SubElement(item, 'Description').text = 'JY deployment background (experimental)'
                ET.SubElement(item, 'Path').text = legacy
            answer.write_bytes(ET.tostring(root))
        xml(folder.name)
        assert env['staged_plan'](answer, windows) == folder
        # The marker holds a folder name only; the folder is always resolved under
        # the Windows directory being sealed, whatever its drive letter is.
        assert folder.name.encode() in answer.read_bytes() and b'display.exe' not in answer.read_bytes()
        def refused(*names, legacy=None):
            xml(*names, legacy=legacy)
            try: env['staged_plan'](answer, windows)
            except RuntimeError: return True
            return False
        assert refused(folder.name, folder.name)                 # ambiguous
        assert refused('b' * 32)                                 # nothing staged under that name
        assert refused('..\\..\\System32') and refused('test-only') and refused('A' * 32)
        # An answer file that still asks Setup to run the helper by absolute path is not sealed.
        assert refused(folder.name, legacy=subprocess.list2cmdline([str(folder / 'display.exe'), '--setup-background-launch']))
        assert refused(legacy='"F:\\Windows\\Setup\\JY Sysprep\\Background\\x\\display.exe" --setup-background-launch')
        xml(folder.name)
        reg = Registry()
        armed = env['arm_entry'](folder, reg, windows)
        assert reg.value == (armed, 1) and reg.writes == [armed]
        assert armed == subprocess.list2cmdline([str(folder / 'entry.exe')])
        assert 'cmd.exe' not in armed and 'early.cmd' not in armed
        backup = json.loads((folder / 'early-entry-backup.json').read_text())
        assert backup['original'] == r'oobe\windeploy.exe' and backup['armedCommand'] == armed
        # Device preparation runs from RespecializeCmdLine, before CmdLine: it
        # must be wrapped by the same entry, with an explicit role switch.
        wrapped = armed + ' /respecialize'
        assert reg.respecialize == (wrapped, 1) and reg.respecialize_writes == [wrapped]
        assert backup['respecialize'] == dict(original=Registry.STOCK_RESPECIALIZE, originalType=1,
                                              armedCommand=wrapped)
        assert env['native_respecialize'](str(windows / 'System32/Sysprep/sysprep.exe') + ' /respecialize /quiet', windows)
        for value in (r'Sysprep\sysprep.exe /respecialize', r'C:\other\sysprep.exe /respecialize /quiet',
                      Registry.STOCK_RESPECIALIZE + ' & anything', wrapped, None):
            assert not env['native_respecialize'](value, windows)
        (folder / 'early-entry-backup.json').unlink()
        # Older Windows without the value, or a non-stock command: CmdLine only.
        for unusual in (None, r'third-party.exe /respecialize'):
            plain = Registry(respecialize=unusual)
            assert env['arm_entry'](folder, plain, windows) == armed
            assert not plain.respecialize_writes and plain.value == (armed, 1)
            assert json.loads((folder / 'early-entry-backup.json').read_text())['respecialize'] is None
            (folder / 'early-entry-backup.json').unlink()
        other = Registry('third-party-setup.exe')
        try: env['arm_entry'](folder, other, windows)
        except RuntimeError: pass
        else: raise AssertionError('Third-party entry overwritten')
        assert not other.writes and not other.respecialize_writes
        assert not (folder / 'early-entry-backup.json').exists()
        failed = Registry()
        failed.corrupt_once = True
        try: env['arm_entry'](folder, failed, windows)
        except RuntimeError: pass
        else: raise AssertionError('Failed verification accepted')
        assert failed.value == (r'oobe\windeploy.exe', 1)
        # A failed CmdLine write must also put the stock respecialize command back.
        assert failed.respecialize == (Registry.STOCK_RESPECIALIZE, 1)
        (folder / 'early-entry-backup.json').unlink()
        (folder / 'entry.exe').write_bytes(b'tampered')
        try: env['staged_plan'](answer, windows)
        except RuntimeError: pass
        else: raise AssertionError('Changed native entry accepted')
        (folder / 'entry.exe').write_bytes(entry_data)
        assert env['staged_plan'](answer, windows) == folder
        answer.write_text('<unattend xmlns="urn:schemas-microsoft-com:unattend"/>')
        assert env['staged_plan'](answer, windows) is None

        # Exercise executor control flow with only dummy processes/BCD/power.
        calls = []
        stamp = [1]
        native_answer = native.parent / 'unattend.xml'
        native_answer.write_text('fixture')
        def system_command(command, **kwargs):
            calls.append('sysprep')
            assert '/quit' in command
            stamp[0] = 2
            return SimpleNamespace(returncode=0)
        logger = SimpleNamespace(info=lambda *a, **k: None, exception=lambda *a, **k: None,
                                 warning=lambda *a, **k: None)
        imports = dict(staged_plan=lambda path: folder,
                       arm_entry=lambda path: calls.append('arm'))
        def guarded_import(name, *args, **kwargs):
            if name == 'sysprep.admin_job':
                def dispatch(*args, **kwargs):
                    assert kwargs == dict(require_multiboot=False)
                    calls.append('dispatch')
                    return {'fixture': True}
                return SimpleNamespace(dispatch_and_wait=dispatch)
            if name == 'sysprep.leftovers':
                return SimpleNamespace(schedule_cleanup=lambda log, bundle: None)
            if name == 'sysprep.answer_file':
                return SimpleNamespace(has_credentials=lambda path: False, remove_after_sealing=None)
            assert name == 'sysprep.setup_background_early'
            return SimpleNamespace(**imports)
        class FakeRecord:
            path = 'fixture-only'
            def __init__(self, *args, **kwargs): self.data = {}
            def update(self, stage, **kwargs): self.data.update(kwargs, stage=stage)
        ns = definitions('sysprep/executor.py', dict(Path=Path, logger=logger,
                         ExecutionRecord=FakeRecord,
                         BootCompatibilityError=RuntimeError, sysprep_directory=lambda: native.parent,
                         prepare_boot_plan=lambda: SimpleNamespace(multiboot=False, identifier='fixture', backup_directory='fixture'),
                         run_system_command=system_command))
        ns['__builtins__'] = dict(vars(builtins), __import__=guarded_import)
        ns['_success_stamp'] = lambda path: stamp[0]
        ns['complete_power_action'] = lambda action: calls.append(action)
        (native.parent / 'sysprep.exe').write_bytes(b'fixture')
        ns['run_sysprep']('oobe', 'reboot', native_answer)
        assert calls == ['sysprep', 'arm', 'reboot']
        calls[:] = []
        assert ns['run_sysprep']('oobe', 'reboot', native_answer, isolate=True) == {'fixture': True}
        assert calls == ['dispatch']  # Single-system background must dispatch too.
        calls[:] = []
        stamp[0] = 1
        def fail_arm(path): raise RuntimeError('fixture arm failure')
        imports['arm_entry'] = fail_arm
        ns['collect_sysprep_logs'] = lambda: None
        try: ns['run_sysprep']('oobe', 'reboot', native_answer)
        except RuntimeError: pass
        else: raise AssertionError('Arm failure accepted')
        assert calls == ['sysprep']
        jobs = definitions('sysprep/admin_job.py', {})
        confirmed = jobs['deployment_confirmed']
        assert confirmed(dict(sysprepSucceeded=True, bcdVerified=True))
        assert confirmed(dict(sysprepSucceeded=True, bcdVerified=False, bcdRequired=False, backgroundEntryArmed=True))
        for result in (None, {}, dict(sysprepSucceeded=True, bcdVerified=False),
                       dict(sysprepSucceeded=True, bcdVerified=False, bcdRequired=True, backgroundEntryArmed=True),
                       dict(sysprepSucceeded=False, bcdVerified=True)):
            assert not confirmed(result)
    report = dict(fakeRegistryPassed=True, unknownEntryPreserved=True, backupAndRollbackPassed=True,
                  respecializeEntryWrappedWhenStock=True, respecializeRollbackPassed=True,
                  nonStockRespecializePreserved=True, answerFileCarriesFolderNameOnly=True,
                  legacyRunSynchronousAnswerRefused=True,
                  nativeGuiEntryRegistered=True, nativeEntryHashValidationPassed=True,
                  powerAfterSuccessfulArmOnly=True, windowsApiCalled=False, executableStarted=False,
                  singleSystemBackgroundDispatchPassed=True, explicitWorkerCompletionChecksPassed=True,
                  actualDevicePreparationCoverageValidated=False)
    (ROOT / 'docs/SETUP-BACKGROUND-EARLY-CHECK.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    check()
