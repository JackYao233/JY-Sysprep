import os
WORKER = True
BUILD_FOLDER = 'alpha06-release'
EXTRA_DATAS = [(os.path.join(os.path.dirname(os.path.abspath(SPEC)), 'licenses', 'third-party'), 'licenses')]
EXTRA_DATAS += [(os.path.join(os.path.dirname(os.path.abspath(SPEC)), 'build', 'native-setup-entry', 'JY Setup Entry.exe'), '.')]
with open(os.path.join(os.path.dirname(os.path.abspath(SPEC)), 'tools', 'single_exe_spec.py'), encoding='utf-8') as stream:
    exec(compile(stream.read(), 'single_exe_spec.py', 'exec'))
