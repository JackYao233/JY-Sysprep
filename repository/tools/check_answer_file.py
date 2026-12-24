"""Answer file protection: real ACLs on temporary files, everything else faked.

Creates files only below build/. Sysprep, BCD, power, registry and the worker are
fixtures; no application, Sysprep or packaged program is started.
"""
import ast
import builtins
from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from typing import Optional
from xml.etree import ElementTree as ET

ROOT = Path(__file__).absolute().parents[1]
PASSWORD = "fixture <&> 密码"
JOB = "JY-Sysprep-Job-" + "a" * 32


def load(relative, name):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / relative))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def definitions(relative, namespace):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Assign))]
    exec(compile(tree, relative, "exec"), namespace)
    return namespace


class Log:
    def __init__(self): self.lines = []
    def info(self, text, *args): self.lines.append(("info", text % args if args else text))
    def warning(self, text, *args, **kwargs): self.lines.append(("warning", text % args if args else text))
    def exception(self, text, *args): self.lines.append(("exception", text % args if args else text))


def acl(path):
    output = subprocess.run([str(Path(os.environ["WINDIR"]) / "System32/icacls.exe"), str(path)],
                            stdout=subprocess.PIPE, check=True).stdout.decode("oem", "replace")
    return output.replace(str(path), "").upper()


def answer_xml(create, config_class, context, account=True):
    config = config_class()
    if account:
        config.admin_username, config.admin_password, config.auto_logon = "DeployUser", PASSWORD, True
    return create(context, config)


def check():
    module = load("sysprep/answer_file.py", "answer_file_under_check")
    config_class = definitions("sysprep/config.py", {"dataclass": dataclass, "Optional": Optional})["SysprepConfig"]
    context = SimpleNamespace(arch="AMD64", family="Windows 11", supports_wireless_oobe=True,
                              supports_online_accounts=True, supports_local_account_screen=False)
    written = []
    with tempfile.TemporaryDirectory(dir=str(ROOT / "build"), prefix="answer-file-check-") as temporary:
        base = Path(temporary)
        windows, common = base / "Windows", base / "ProgramData"
        sysprep = windows / "System32/Sysprep"
        sysprep.mkdir(parents=True)
        (windows / "Panther").mkdir()
        (common / JOB).mkdir(parents=True)
        generator = definitions("sysprep/unattend/generator.py",
                                {"ET": ET, "Path": SimpleNamespace(home=lambda: base / "home"),
                                 "sysprep_directory": lambda: sysprep,
                                 "write_unattend": lambda xml, path, private=False: written.append((xml, Path(path), private))})
        real_import = builtins.__import__
        def generator_import(name, *args, **kwargs):
            return module if name == "sysprep.answer_file" else real_import(name, *args, **kwargs)
        generator["__builtins__"] = dict(vars(builtins), __import__=generator_import)
        with_account = answer_xml(generator["create_xml"], config_class, context)
        without = answer_xml(generator["create_xml"], config_class, context, account=False)

        # Test mode: no real password on the desktop; formal mode: private file.
        config = config_class(test_only=True, admin_username="DeployUser", admin_password=PASSWORD, auto_logon=True)
        generator["generate"](context, config)
        xml, path, private = written.pop()
        values = [n.text for n in ET.fromstring(xml.split("\n", 1)[1]).iter(module.UNATTEND + "Value")]
        assert values == [module.TEST_PASSWORD] * 2 and not private and path.parent.name == "Desktop"
        assert "占位文字" in xml and config.admin_password == PASSWORD
        config.test_only = False
        generator["generate"](context, config)
        xml, path, private = written.pop()
        assert private and path == sysprep / "unattend.xml" and xml == with_account and "占位文字" not in xml

        # Real file: an existing readable file is replaced by a private one.
        target = sysprep / "unattend.xml"
        target.write_text("old", encoding="utf-8")
        assert "(I)" in acl(target)
        writer = load("sysprep/unattend/writer.py", "writer_under_check")
        # The exact ACL used for sealing. This check is not elevated, so it is
        # itself locked out of the file; the owner resets the ACL to clean up.
        locked = sysprep / "locked.xml"
        os.close(module.create_private_file(locked))
        listing = acl(locked)
        assert "(I)" not in listing and "SYSTEM:(F)" in listing and "ADMINISTRATORS:(F)" in listing
        assert listing.count(":(") == 2, listing
        subprocess.run([str(Path(os.environ["WINDIR"]) / "System32/icacls.exe"), str(locked), "/reset"],
                       stdout=subprocess.PIPE, check=True)
        # Replacement, with the owner additionally allowed so the check can read it.
        sealing_sddl, module.PRIVATE_SDDL = module.PRIVATE_SDDL, module.PRIVATE_SDDL + "(A;;FA;;;OW)"
        module.write_private(with_account, target)
        module.PRIVATE_SDDL = sealing_sddl
        assert sealing_sddl == "D:P(A;;FA;;;SY)(A;;FA;;;BA)"
        listing = acl(target)
        assert "(I)" not in listing and "USERS" not in listing and listing.count(":(") == 3, listing
        assert not list(sysprep.glob("*.tmp"))
        writer.write_unattend(with_account, base / "plain.xml")
        assert target.read_bytes() == (base / "plain.xml").read_bytes()

        def put(path, text):
            if path.exists(): path.unlink()
            path.write_text(text, encoding="utf-8")
        cached = windows / "Panther/unattend.xml"
        job = common / JOB / "unattend.xml"
        registered = [None]
        module._locations = lambda: (windows, common)
        module._registered_answer = lambda: registered[0]
        put(target, with_account)
        assert module.has_credentials(target)
        put(base / "none.xml", without)
        assert not module.has_credentials(base / "none.xml")

        def attempt(answer):
            log = Log()
            result = module.remove_after_sealing(answer, log)
            assert PASSWORD not in str(log.lines) + str(result)
            return result
        # Kept: no cache, cache without this account, cache already scrubbed, registry pointer.
        assert not attempt(target)["answerFileRemoved"] and target.is_file()
        for text in (without, with_account.replace("DeployUser", "Other"),
                     ET.tostring(scrub(ET.fromstring(with_account.split("\n", 1)[1]), module), encoding="unicode")):
            put(cached, text)
            assert not attempt(target)["answerFileRemoved"] and target.is_file()
        put(cached, with_account)
        registered[0] = str(target)
        assert not attempt(target)["answerFileRemoved"] and target.is_file()
        registered[0] = r"X:\other\unattend.xml"
        # Isolated worker: its job copy and the original are both removed.
        put(job, with_account)
        result = attempt(job)
        assert result["answerFileRemoved"] and len(result["answerFileRemovedPaths"]) == 2
        assert not job.exists() and not target.exists() and cached.is_file()
        # Files outside the two known locations are never deleted.
        for other in (base / "unattend.xml", common / "JY-Sysprep-Job-x" / "unattend.xml", sysprep / "other.xml"):
            other.parent.mkdir(exist_ok=True)
            put(other, with_account)
            assert not attempt(other)["answerFileRemoved"] and other.is_file()
        # A locked file is reported, not fatal.
        put(target, with_account)
        original_delete, module._delete = module._delete, lambda path: (_ for _ in ()).throw(PermissionError("locked"))
        assert not attempt(target)["answerFileRemoved"] and target.is_file()
        module._delete = original_delete
        assert attempt(target)["answerFileRemoved"] and not target.exists()
        # Leftovers of earlier runs: only files with a password in real job folders.
        put(job, with_account)
        clean = common / ("JY-Sysprep-Job-" + "b" * 32) / "unattend.xml"
        clean.parent.mkdir()
        put(clean, without)
        assert module.remove_stale_job_answers(Log()) == 1
        assert not job.exists() and clean.is_file() and (common / "JY-Sysprep-Job-x/unattend.xml").is_file()

        check_flow(base, with_account, without, module)
    report = dict(formalAnswerFileAcl="SYSTEM and Administrators only, not inherited",
                  existingReadableFileReplaced=True, testFileHasNoRealPassword=True,
                  removedOnlyWhenWindowsCacheHasAccount=True, onlyKnownLocationsDeleted=True,
                  staleJobCopiesRemoved=True, removalAfterConfirmedSuccessBeforePower=True,
                  noAccountSysprepCommandUnchanged=True, leftoversNamedBeforePower=True, cleanupFailureDoesNotBlockSealedSystem=True,
                  windowsApiCalled="CreateFileW with ACL on temporary files only",
                  sysprepExecuted=False, applicationExecuted=False, vmValidated=False)
    (ROOT / "docs/ANSWER-FILE-CHECK.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


def scrub(root, module):
    for node in root.iter(module.UNATTEND + "Value"):
        node.text = module.SCRUBBED
    return root


def check_flow(base, with_account, without, module):
    folder = base / "flow"
    folder.mkdir()
    (folder / "sysprep.exe").write_bytes(b"fixture; not executable")
    answer = folder / "unattend.xml"

    def run(xml, multiboot=False, background=False, isolate=False, succeed=True, kept=False, action="shutdown"):
        answer.write_text(xml, encoding="utf-8")
        calls, stamp = [], [1]
        class Record:
            path = "fixture"
            def __init__(self, *args, **kwargs): self.data = {}
            def update(self, stage, **details): self.data.update(details, stage=stage)
        def command(arguments, **kwargs):
            calls.append([a for a in arguments if a in ("/quit", "/shutdown", "/reboot")][0])
            if succeed: stamp[0] = 2
            return SimpleNamespace(returncode=0)
        def remove(path, logger):
            assert Path(path) == answer
            calls.append("clean")
            return {"answerFileRemoved": not kept}
        def dispatch(*args, **kwargs):
            calls.append(("dispatch", kwargs["require_multiboot"]))
            return {}
        modules = {"sysprep.setup_background_early": SimpleNamespace(
                       staged_plan=lambda path: folder if background else None,
                       arm_entry=lambda path: calls.append("arm")),
                   "sysprep.answer_file": SimpleNamespace(has_credentials=module.has_credentials, remove_after_sealing=remove),
                   "sysprep.leftovers": SimpleNamespace(
                       schedule_cleanup=lambda log, bundle: calls.append("leftovers")),
                   "sysprep.admin_job": SimpleNamespace(dispatch_and_wait=dispatch)}
        ns = definitions("sysprep/executor.py", dict(
            Path=Path, logger=Log(), ExecutionRecord=Record, BootCompatibilityError=RuntimeError,
            sysprep_directory=lambda: folder, run_system_command=command, collect_sysprep_logs=lambda: None,
            repair_boot_plan=lambda plan: calls.append("bcd"),
            prepare_boot_plan=lambda: SimpleNamespace(multiboot=multiboot, identifier="x", backup_directory="fixture")))
        ns["__builtins__"] = dict(vars(builtins), __import__=lambda name, *a, **k: modules[name])
        ns["_success_stamp"] = lambda path: stamp[0]
        ns["complete_power_action"] = lambda selected: calls.append(selected)
        try:
            result = ns["run_sysprep"]("oobe", action, answer, isolate=isolate)
        except RuntimeError:
            return calls, None
        return calls, result

    assert run(without)[0] == ["leftovers", "/shutdown"]          # Sysprep still shuts down itself
    assert run(without, background=True)[0] == ["/quit", "arm", "leftovers", "shutdown"]
    assert run(without, multiboot=True)[0] == ["/quit", "bcd", "leftovers", "shutdown"]
    assert run(without, isolate=True)[0] == ["leftovers", "/shutdown"]
    calls, single = run(with_account)
    assert calls == ["/quit", "clean", "leftovers", "shutdown"]
    assert run(with_account, action="reboot")[0] == ["/quit", "clean", "leftovers", "reboot"]
    assert run(with_account, action="quit")[0] == ["/quit", "clean", "leftovers", "quit"]
    assert run(with_account, background=True)[0] == ["/quit", "arm", "clean", "leftovers", "shutdown"]
    assert run(with_account, multiboot=True)[0] == ["/quit", "bcd", "clean", "leftovers", "shutdown"]
    assert run(with_account, multiboot=True, background=True)[0] == ["/quit", "arm", "bcd", "clean", "leftovers", "shutdown"]
    assert run(with_account, isolate=True)[0] == [("dispatch", False)]
    assert run(with_account, isolate=True, multiboot=True)[0] == [("dispatch", True)]
    assert run(with_account, succeed=False) == (["/quit"], None)  # no success, no delete, no power
    assert run(with_account, kept=True)[0] == ["/quit", "clean", "leftovers", "shutdown"]

    confirmed = definitions("sysprep/admin_job.py", {})["deployment_confirmed"]
    assert confirmed(single) and not confirmed(run(without)[1])
    assert not confirmed(dict(single, bcdRequired=True)) and not confirmed(dict(single, sysprepSucceeded=False))


if __name__ == "__main__":
    check()
