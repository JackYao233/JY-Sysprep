"""Pure identity matching and fake-window lifecycle; no Windows API calls."""
import ast
import json
import os
from pathlib import Path
import tempfile
import uuid

ROOT = Path(__file__).absolute().parents[1]
tree = ast.parse((ROOT / 'utils/setup_progress.py').read_text(encoding='utf-8'))
tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
ns = dict(Path=Path, os=os, uuid=uuid, json=json)
exec(compile(tree, 'setup_progress definitions only', 'exec'), ns)
match = ns['preparation_window']
# Real identity on current Windows: class "FirstUXWndClass" (WinLGDep.dll, sppnp.dll,
# windeploy.exe), created by winlogon, with a localized title ("进度" on zh-CN).
native = dict(handle=123, pid=55, windowClass='FirstUXWndClass', title='进度',
              image=r'C:\Windows\System32\winlogon.exe', visible=True)
assert match(native, r'C:\Windows')
for accepted in (dict(windowClass='firstuxwndclass'), dict(windowClass='FirstUXWnd', title='FirstUXWnd'),
                 dict(title='First UX'), dict(image=r'C:\Windows\System32\oobe\windeploy.exe'),
                 dict(image=r'C:\Windows\System32\Sysprep\sysprep.exe')):
    assert match(dict(native, **accepted), r'C:\Windows')
for overrides in (dict(image=r'C:\User\windeploy.exe'), dict(windowClass='#32770'),
                  dict(windowClass='OtherWindow', title='进度'), dict(image=''),
                  dict(windowClass='OtherWindow', title='First UX Window'),
                  dict(windowClass='OtherWindow', title='Unrelated')):
    assert not match(dict(native, **overrides), r'C:\Windows')
# The observer only records; it has no hide/restore path at all.
records = []
class ObservedWindows:
    def __init__(self): self.text, self.calls = '正在准备设备 5%', []
    def enumerate(self): return [dict(native), dict(native, handle=124, image=r'C:\Other\setup.exe')]
    def child_texts(self, handle): return [self.text] if self.text else []
    def __getattr__(self, name): raise AssertionError('Observer must not call ' + name)
observed = ObservedWindows()
def real_shaped_log(stage, **details):
    # Same shape as utils.setup_background_runtime.log: a details key named
    # "pid" or "stage" must raise here exactly as it does in the real logger.
    dict(stage=stage, utc='fixture', pid=0, **details)
    records.append((stage, details))
observer = ns['PreparationObserver'](r'C:\Windows', observed, real_shaped_log, limit=5)
observer.tick()
observer.tick()  # Unchanged state is not logged again.
assert not observer.failed, records
assert [r[1]['recognised'] for r in records] == [True, False] and records[0][1]['text'] == '正在准备设备 5%'
assert records[0][1]['window']['pid'] == 55 and records[0][1]['window']['windowClass'] == 'FirstUXWndClass'
assert observer.text == '正在准备设备 5%'  # What the image repeats on top of itself.
observed.text = '准备就绪'
observer.tick()
assert len(records) == 4 and records[2][1]['text'] == '准备就绪' and observer.text == '准备就绪'
observed.text = '正在重新启动'
observer.tick()
assert records[-1][0] == 'native_progress_window_log_limit_reached' and len(records) == 6
observer.tick()
assert len(records) == 6
# The caption keeps following the splash after the log limit, and clears with it.
observed.text = '正在准备设备 100%'
observer.tick()
assert observer.text == '正在准备设备 100%' and len(records) == 6
observed.text = ''
observer.tick()
assert observer.text == '' and not observer.failed
# A splash that is hidden or not owned by a native process is never repeated.
class HiddenWindows(ObservedWindows):
    def enumerate(self): return [dict(native, visible=False), dict(native, handle=124, image=r'C:\Other\setup.exe')]
hidden = ns['PreparationObserver'](r'C:\Windows', HiddenWindows(), real_shaped_log)
hidden.tick()
assert hidden.text == '' and not hidden.failed
with tempfile.TemporaryDirectory(dir=str(ROOT / 'build'), prefix='setup-progress-check-') as temp:
    folder = Path(temp)
    events = []
    class FakeWindows:
        live = True
        successful = True
        def __init__(self): self.hidden, self.restored = [], []
        def alive(self, pid): return self.live and pid == 99
        def enumerate(self):
            return [native, dict(native, handle=124, image=r'C:\Other\setup.exe')]
        def hide(self, info):
            lease = ns['read_lease'](folder / 'progress-restore.json')
            assert info in lease['windows']  # Durable restore record precedes hide.
            self.hidden.append(info['handle'])
            return self.successful
        def restore(self, records, windows, log):
            self.restored.extend(i['handle'] for i in records)
    fake = FakeWindows()
    controller = ns['ProgressCover'](folder, r'C:\Windows', fake,
                                    lambda stage, **kw: events.append(stage), lambda: None)
    controller.tick()
    assert not fake.hidden
    data = ns['read_lease'](folder / 'progress-restore.json')
    ready = dict(schema=1, pid=data['pid'], token=data['token'], guardianPid=99)
    ns['save_lease'](folder / 'progress-restore-ready.json', ready)
    controller.tick()
    assert fake.hidden == [123] and 'native_progress_hide_requested' in events
    controller.close()
    assert fake.restored == [123] and ns['read_lease'](controller.lease)['done']
    # A stale handshake cannot authorize hiding in the next display process.
    fresh = FakeWindows()
    second = ns['ProgressCover'](folder, r'C:\Windows', fresh, lambda *a, **k: None, lambda: None)
    second.tick()
    assert not fresh.hidden
    ready.update(token=second.data['token'], pid=second.data['pid'])
    ns['save_lease'](second.ready, ready)
    fresh.live = False
    second.tick()
    assert second.disabled and not fresh.hidden
    # Hiding failure disables further suppression and restores what was recorded.
    third_native = FakeWindows()
    third_native.successful = False
    third = ns['ProgressCover'](folder, r'C:\Windows', third_native, lambda *a, **k: None, lambda: None)
    ready.update(token=third.data['token'], pid=third.data['pid'])
    ns['save_lease'](third.ready, ready)
    third.tick()
    assert third.disabled and third_native.restored == [123]
report = dict(nativeIdentityAndPathRestrictionPassed=True, realFirstUxClassRecognised=True,
              readOnlyObserverPassed=True, displayHidesNativeWindow=False, noHideWithoutLiveRestorerPassed=True,
              journalBeforeHidePassed=True, staleHandshakeRejected=True, failureRestorationPassed=True,
              windowsApiCalled=False, childProcessStarted=False, actualPreparationCoverageValidated=False)
(ROOT / 'docs/SETUP-PROGRESS-CHECK.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps(report, indent=2))
