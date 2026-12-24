"""PE/import and source-flow review only; NEVER launches the native entry."""
import hashlib
import json
from pathlib import Path
import pefile

ROOT = Path(__file__).absolute().parents[1]
source = (ROOT / 'tools/native_setup_entry.asm').read_text(encoding='utf-8')
path = ROOT / 'build/native-setup-entry/JY Setup Entry.exe'
raw = path.read_bytes()
image = pefile.PE(data=raw)
try:
    header = image.OPTIONAL_HEADER
    assert image.FILE_HEADER.Machine == 0x8664 and header.Subsystem == 2
    assert (header.MajorSubsystemVersion, header.MinorSubsystemVersion) == (6, 0)
    assert header.SizeOfStackReserve >= 1024 * 1024
    imports = {e.dll.decode().lower(): [i.name.decode() for i in e.imports] for e in image.DIRECTORY_ENTRY_IMPORT}
    assert set(imports) == {'kernel32.dll', 'advapi32.dll', 'user32.dll'}
    functions = {name for values in imports.values() for name in values}
    assert {'CreateProcessW', 'RegQueryValueExW', 'RegSetValueExW', 'GetThreadDesktop', 'WaitForSingleObject',
            'WaitForMultipleObjects', 'CreateEventW', 'GetCommandLineW'} <= functions
    assert not functions & {'ShellExecuteW', 'system', 'WinExec', 'SwitchDesktop', 'SetThreadDesktop',
                            'CreateProcessAsUserW', 'InitiateSystemShutdownExW', 'ExitWindowsEx',
                            'ShowWindow', 'ShowWindowAsync', 'TerminateProcess', 'OpenProcessToken'}
    assert image.DIRECTORY_ENTRY_BASERELOC
    # The strings that decide what gets executed and what is written back.
    for text in ('Sysprep\\sysprep.exe /respecialize /quiet', 'oobe\\windeploy.exe', ' /respecialize',
                 'RespecializeCmdLine', 'Local\\JYSetupBackgroundReady'):
        assert text.encode('utf-16-le') in raw, text
finally:
    image.close()
assert 'early.cmd' not in source and 'cmd.exe' not in source
setup = source[source.index('setup_mode:'):source.index('respecialize_mode:')]
respecialize = source[source.index('respecialize_mode:'):source.index('optional_image:')]
# CmdLine role: Setup state and ownership are checked before the stock value is written back,
# and that happens before anything optional.
assert setup.index('cmp dword [setup_state],1') < setup.index('invoke RegSetValueExW')
assert setup.index('invoke lstrcmpiW,current_command,expected_command') < setup.index('invoke RegSetValueExW')
assert setup.index('invoke RegSetValueExW') < setup.index('release_respecialize') < setup.index('jmp optional_image')
# Respecialize role: stock command restored first; nothing runs unless Windows asked for it.
assert (respecialize.index('invoke lstrcmpiW,current_command,expected_respecialize')
        < respecialize.index('invoke RegSetValueExW') < respecialize.index('je optional_image'))
assert respecialize.index('jnz respecialize_requested') < respecialize.index('invoke ExitProcess,2') \
    < respecialize.index('respecialize_requested:')
assert source.index('optional_image:') < source.index('native_setup:') < source.index('run_respecialize:')
# The image is optional in both roles and its wait is bounded.
assert 'image_failed:\n  note image_unavailable\nimage_done:' in source
assert 'invoke WaitForMultipleObjects,2,wait_handles,0,READY_WAIT_MS' in source and 'READY_WAIT_MS = 10000' in source
assert 'restore_failed:\n  note restore_error\nclose_then_native:\n  release_respecialize' in source
assert source.count('invoke ExitProcess,[exit_code]') == 2
assert 'invoke CreateProcessW,sysprep_path,command,0,0,0,0,0,system_dir,startup,child' in source
# No message box may block the early respecialize stage.
tail = source[source.index('run_respecialize:'):source.index('close_invalid:')]
assert 'MessageBoxW' not in tail
# Handles must be passed as full 64-bit values (the fastcall macro sizes by label).
assert '\n  child rq 3' in source and 'child rb' not in source
report = dict(file=path.name, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest().upper(),
              x64GuiNt60=True, noConsoleOrCrtImports=True, dependencies=sorted(imports),
              originalEntryRestorationAndNativeFallbackSourceReviewed=True,
              respecializeRoleSourceReviewed=True, fullWidthProcessHandles=True,
              nativeEntryExecuted=False, nativeFallbackRuntimeTested=False)
(ROOT / 'docs/NATIVE-SETUP-ENTRY-CHECK.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps(report, indent=2))
