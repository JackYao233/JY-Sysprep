import os
WORKER = False
BUILD_FOLDER = 'alpha06-release'
PACKAGE_NAME = 'JY Sysprep Alpha 0.6 x64'
PACKAGE_DOC = 'ALPHA-0.6.md'
EXTRA_DATAS = [(os.path.join(os.path.dirname(os.path.abspath(SPEC)), 'build', 'native-setup-entry', 'JY Setup Entry.exe'), '.')]
with open(os.path.join(os.path.dirname(os.path.abspath(SPEC)), 'tools', 'single_exe_spec.py'), encoding='utf-8') as stream:
    exec(compile(stream.read(), 'single_exe_spec.py', 'exec'))
