"""AST-loaded functions over a fake environment and temporary folders. No OS actions."""
import ast
import builtins
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).absolute().parents[1]


def definitions(relative, namespace):
    tree = ast.parse((ROOT / relative).read_text(encoding='utf-8'))
    tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.Assign))]
    exec(compile(tree, relative, 'exec'), namespace)
    return namespace


def check():
    environment = {}
    paths = definitions('sysprep/paths.py', dict(os=SimpleNamespace(environ=environment), Path=Path))
    guard = paths['system_drive_guard']
    assert guard() == (True, 'C:')                             # default Windows directory
    for windir in (r'C:\Windows', r'c:\windows', 'C:/WINNT'):
        environment['WINDIR'] = windir
        assert guard() == (True, 'C:'), windir
    for windir, drive in ((r'F:\Windows', 'F:'), (r'd:\Windows', 'D:'), (r'\\server\share\Windows', r'\\SERVER\SHARE'),
                          ('Windows', '')):
        environment['WINDIR'] = windir
        assert guard() == (False, drive), windir
    # Unconditional: nothing in the environment lifts the block.
    environment['WINDIR'] = r'F:\Windows'
    for name in ('JY_SYSPREP_ALLOW_NON_C_SYSTEM_DRIVE', 'JY_SYSPREP_TEST', 'ALLOW_NON_C'):
        environment[name] = '1'
    assert guard() == (False, 'F:')

    # Preflight: every other check passes on fixture files; only the drive decides.
    with tempfile.TemporaryDirectory(dir=str(ROOT / 'build'), prefix='drive-guard-check-') as temp:
        windows = Path(temp) / 'Windows'
        actions = windows / 'System32/Sysprep/ActionFiles'
        actions.mkdir(parents=True)
        (windows / 'Panther').mkdir()
        (windows / 'System32/Sysprep/sysprep.exe').write_bytes(b'fixture only; not executable')
        for name in ('Generalize.xml', 'Specialize.xml', 'Cleanup.xml', 'Respecialize.xml'):
            (actions / name).write_text('<fixture/>')
        state = {'guard': (True, 'C:')}
        logger = SimpleNamespace(warning=lambda *args: None, info=lambda *args: None)
        preflight = definitions('sysprep/preflight.py', dict(Path=Path, logger=logger, windows_directory=lambda: windows))

        def guarded_import(name, *args, **kwargs):
            if name == 'sysprep.readiness':                     # covered by tests/test_readiness.py
                return SimpleNamespace(readiness_checks=lambda windows, drive: [])
            if name != 'sysprep.paths':
                raise RuntimeError('Forbidden import ' + name)
            return SimpleNamespace(system_drive_guard=lambda: state['guard'])
        preflight['__builtins__'] = dict(vars(builtins), __import__=guarded_import)
        run = preflight['run_preflight']

        result = run()
        assert result['passed'] and not result['failed']
        item = [c for c in result['checks'] if c['name'] == 'Windows 位于 C: 盘'][0]
        assert item['ok'] and item['critical']

        state['guard'] = (False, 'F:')
        result = run()
        assert not result['passed'] and [c['name'] for c in result['critical_failed']] == ['Windows 位于 C: 盘']
        assert 'F:' in result['critical_failed'][0]['path'] and '封装后系统盘会变为 C:' in result['critical_failed'][0]['path']
        report = preflight['format_preflight_report'](result)
        assert '✗ [关键] Windows 位于 C: 盘' in report and '预检失败' in report

        state['guard'] = (False, '')
        assert '未知盘符' in run()['critical_failed'][0]['path']

    # No switch anywhere: not on the command line, in the environment or in the interface.
    for source in list(ROOT.glob('*.py')) + [p for folder in ('core', 'gui', 'osdetect', 'sysprep', 'utils')
                                             for p in (ROOT / folder).rglob('*.py')]:
        text = source.read_text(encoding='utf-8-sig')
        assert 'ALLOW_NON_C' not in text and 'allow-non-c' not in text, source
    # The same check guards all three stages: wizard start, before sealing, and the worker.
    main = (ROOT / 'main.py').read_text(encoding='utf-8')
    assert main.count('run_preflight()') >= 2 and 'if not latest["passed"]' in main
    worker = (ROOT / 'sysprep/admin_job.py').read_text(encoding='utf-8')
    assert 'latest = run_preflight(str(folder / "unattend.xml"))' in worker and 'if not latest["passed"]' in worker
    assert 'self.btn_next.configure(state="normal" if self.preflight["passed"] else "disabled")' in \
        (ROOT / 'gui/app.py').read_text(encoding='utf-8')
    report = dict(nonCSystemDriveBlocksPreflight=True, defaultAndCDriveUnaffected=True,
                  noOverrideInEnvironmentCommandLineOrInterface=True, enforcedAtWizardSealingAndWorker=True,
                  windowsApiCalled=False, executableStarted=False, vmValidated=False)
    (ROOT / 'docs/SYSTEM-DRIVE-GUARD-CHECK.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    check()
