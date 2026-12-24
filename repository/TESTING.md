# Alpha 0.6 test execution boundaries

This project can execute real Sysprep, BCD edits and shutdown/restart commands.
Earlier mocked tests restarted the development host twice; see
[the incident record](docs/CANDIDATE-4-TEST-SAFETY.md).

**Test mode is off by default since Alpha 0.6.** The wizard runs Sysprep after the
final confirmation unless test mode is selected on the basic settings page.

Do not run the full test suite, generated EXEs, deployment workers or privileged
flow probes on an everyday host. Use a disposable isolated VM with recoverable
snapshots and no writable host shares or mounted host disks. Mocking alone is
not an execution boundary. Do not add test discovery or application execution
to automatic host setup or CI without reviewing these constraints.

## Windowless checks

These use simulated data and temporary files. They open no window and start
neither Sysprep nor BCDEdit. Create an empty `build/` folder first and run them
one by one with the build environment's Python 3.6.8, from `repository/`:

- `python -B tools/<name>.py` for `check_alpha06_logs`, `check_alpha06_personalization`,
  `check_alpha06_source`, `check_answer_file`, `check_setup_background`,
  `check_setup_background_early`, `check_setup_progress` and `check_system_drive_guard`.
  `check_native_setup_entry` also needs `build/native-setup-entry/JY Setup Entry.exe`.
- `python -B -m unittest tests.<name>` for `test_admin_job`, `test_boot`,
  `test_execution_record`, `test_leftovers`, `test_readiness`, `test_settings_file`,
  `test_system_job` and `test_system_process`.

`tests/test_gui.py` opens real windows and is skipped unless it is enabled
explicitly. `test_tui`, `test_interfaces`, `test_vista` and
`test_python37_compatibility` date from earlier versions; they can fail or wait
for input, and belong in a VM.

## In a test VM

`--runtime-self-test` checks diagnostic GUI/runtime data and a read-only system
command. `--admin-worker-self-test` stages a probe under the current elevated
administrator, without Sysprep, BCD operations or power actions. Both still
launch real application processes and belong in the VM.

Formal deployment must be checked from a pre-deployment snapshot, including
the selected power action, OOBE and reaching the desktop. The results for this
release are in [docs/ALPHA-0.6-VM-RESULTS-2026-12-22.md](docs/ALPHA-0.6-VM-RESULTS-2026-12-22.md).
This is not certification for every Windows build, server role, account option
or configuration.
