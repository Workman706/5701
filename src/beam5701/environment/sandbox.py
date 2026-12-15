"""Isolated pytest. Keep the original namespace, process limits and seccomp filter."""

import ctypes.util
import json
import os
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from pathlib import Path

OUTPUT_LIMIT = 10 * 1024 * 1024

RUNNER = r"""
import ctypes
import errno
import json
import os
from pathlib import Path
import sys

lib = ctypes.CDLL('/sandbox-lib/libseccomp.so.2', use_errno=True)
lib.seccomp_init.argtypes = [ctypes.c_uint32]
lib.seccomp_init.restype = ctypes.c_void_p
lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
lib.seccomp_rule_add.restype = ctypes.c_int
lib.seccomp_load.argtypes = [ctypes.c_void_p]
lib.seccomp_load.restype = ctypes.c_int
lib.seccomp_release.argtypes = [ctypes.c_void_p]
context = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
if not context:
    raise RuntimeError('seccomp_init failed')

def deny(name, error=errno.EPERM):
    number = lib.seccomp_syscall_resolve_name(name.encode())
    if number >= 0 and lib.seccomp_rule_add(context, 0x00050000 | error, number, 0) != 0:
        raise RuntimeError('seccomp rule failed: ' + name)

for name in (
    'socket', 'socketpair', 'connect', 'bind', 'listen', 'accept', 'accept4',
    'sendto', 'recvfrom', 'sendmsg', 'recvmsg', 'sendmmsg', 'recvmmsg',
    'ptrace', 'process_vm_readv', 'process_vm_writev', 'kcmp',
    'mount', 'umount', 'umount2', 'pivot_root', 'chroot', 'unshare', 'setns',
    'open_tree', 'move_mount', 'fsopen', 'fsconfig', 'fsmount', 'fspick', 'mount_setattr',
    'open_by_handle_at', 'name_to_handle_at', 'bpf', 'perf_event_open', 'userfaultfd',
    'io_uring_setup', 'io_uring_enter', 'io_uring_register',
    'keyctl', 'add_key', 'request_key', 'fanotify_init',
    'init_module', 'finit_module', 'delete_module', 'kexec_load', 'kexec_file_load',
    'reboot', 'swapon', 'swapoff', 'syslog',
    'setsid', 'setpgid', 'rt_sigqueueinfo', 'rt_tgsigqueueinfo',
    'pidfd_open', 'pidfd_getfd', 'pidfd_send_signal',
):
    deny(name)
# Force libc's clone3 fallback, whose flags can be checked by classic seccomp.
deny('clone3', errno.ENOSYS)
class Argument(ctypes.Structure):
    _fields_ = [('arg', ctypes.c_uint), ('op', ctypes.c_int),
                ('datum_a', ctypes.c_uint64), ('datum_b', ctypes.c_uint64)]
lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                     ctypes.c_uint, ctypes.POINTER(Argument)]
lib.seccomp_rule_add_array.restype = ctypes.c_int
clone = lib.seccomp_syscall_resolve_name(b'clone')
for flag in (0x00020000, 0x02000000, 0x04000000, 0x08000000,
             0x10000000, 0x20000000, 0x40000000):
    comparison = Argument(0, 7, flag, flag)  # SCMP_CMP_MASKED_EQ
    if clone >= 0 and lib.seccomp_rule_add_array(context, 0x00050000 | errno.EPERM,
                                               clone, 1, ctypes.byref(comparison)) != 0:
        raise RuntimeError('seccomp clone rule failed')
if lib.seccomp_load(context) != 0:
    raise RuntimeError('seccomp_load failed')
lib.seccomp_release(context)

os.chdir('/work')
sys.path[:0] = ['/work', '/work/src', '/site']
import pytest

class Reports:
    def pytest_runtest_logreport(self, report):
        record = {'nodeid': report.nodeid, 'when': report.when,
                  'outcome': report.outcome, 'duration': report.duration}
        with open('/results/outcomes.jsonl', 'a', encoding='utf-8') as sink:
            sink.write(json.dumps(record) + '\n')

    def pytest_collectreport(self, report):
        if report.failed:
            with open('/results/outcomes.jsonl', 'a', encoding='utf-8') as sink:
                sink.write(json.dumps({'nodeid': report.nodeid, 'when': 'collect',
                                       'outcome': 'failed', 'duration': 0}) + '\n')

nodeids = json.loads(Path('/runner_args.json').read_text())
arguments = ['-q', '--tb=short', '--no-header', '--junitxml=/results/junit.xml',
             '-o', 'cache_dir=/tmp/pytest_cache', '-o', 'addopts='] + nodeids
raise SystemExit(pytest.main(arguments, plugins=[Reports()]))
"""


def _find_seccomp():
    name = ctypes.util.find_library("seccomp")
    if not name:
        raise RuntimeError("libseccomp.so.2 is required; install the OS libseccomp runtime")
    result = subprocess.run(["ldconfig", "-p"], text=True, capture_output=True, check=True)
    for line in result.stdout.splitlines():
        if line.strip().startswith(name + " ") and "=>" in line:
            return Path(line.split("=>", 1)[1].strip())
    raise RuntimeError(f"Cannot locate {name} in ldconfig output")


def _nodeids(values):
    if values is None:
        return ["tests"]
    if isinstance(values, str):
        raise TypeError("nodeids must be a list of pytest node IDs, not one string")
    result = list(values)
    if not result:
        raise ValueError("An empty nodeid list is ambiguous; pass None for the tests directory")
    for value in result:
        if not isinstance(value, str) or not value or "\x00" in value or value.startswith("-"):
            raise ValueError(f"Invalid pytest node ID: {value!r}")
        path = Path(value.split("::", 1)[0])
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"Pytest node ID must stay inside /work: {value!r}")
    return result


def _kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _capture(command, timeout):
    start = time.monotonic()
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        close_fds=True,
        start_new_session=True,
    )
    selector = selectors.DefaultSelector()
    output = {"stdout": bytearray(), "stderr": bytearray()}
    for name in output:
        stream = getattr(process, name)
        os.set_blocking(stream.fileno(), False)
        selector.register(stream, selectors.EVENT_READ, name)
    reason, count = None, 0
    try:
        while selector.get_map():
            if time.monotonic() - start >= timeout and reason is None:
                reason = "timeout"
                _kill_group(process)
            for key, _ in selector.select(0.1):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    key.fileobj.close()
                    continue
                available = max(0, OUTPUT_LIMIT - count)
                output[key.data].extend(chunk[:available])
                count += min(available, len(chunk))
                if len(chunk) > available and reason is None:
                    reason = "output_limit"
                    _kill_group(process)
        process.wait(timeout=5)
    finally:
        # Kill descendants even when the pytest leader has already exited.
        _kill_group(process)
        process.wait(timeout=5)
        selector.close()
        for name in output:
            getattr(process, name).close()
    return {
        "exit_code": process.returncode,
        "stdout": output["stdout"].decode("utf-8", errors="replace"),
        "stderr": output["stderr"].decode("utf-8", errors="replace"),
        "seconds": time.monotonic() - start,
        "timed_out": reason == "timeout",
        "output_truncated": reason == "output_limit",
        "termination_reason": reason,
    }


def _outcomes(path):
    phases, durations = {}, {}
    if path.exists():
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > OUTPUT_LIMIT:
            os.close(descriptor)
            raise ValueError("Invalid sandbox result file")
        with os.fdopen(descriptor, encoding="utf-8") as source:
            for line in source:
                try:
                    row = json.loads(line)
                    nodeid, when, outcome = row["nodeid"], row["when"], row["outcome"]
                    if not isinstance(nodeid, str) or when not in {
                        "setup",
                        "call",
                        "teardown",
                        "collect",
                    }:
                        continue
                    if outcome not in {"passed", "failed", "skipped"}:
                        continue
                    phases.setdefault(nodeid, {})[when] = outcome
                    durations[nodeid] = durations.get(nodeid, 0) + float(row.get("duration", 0))
                except (ValueError, KeyError, TypeError):
                    continue  # A killed pytest may leave its last JSONL line incomplete.
    outcomes = {}
    for nodeid, values in phases.items():
        if any(values.get(phase) == "failed" for phase in ("setup", "teardown", "collect")):
            outcomes[nodeid] = "error"
        elif values.get("call") == "failed":
            outcomes[nodeid] = "failed"
        elif "skipped" in values.values():
            outcomes[nodeid] = "skipped"
        elif values.get("call") == "passed" and values.get("teardown") == "passed":
            outcomes[nodeid] = "passed"
        else:
            outcomes[nodeid] = "error"
    return outcomes, durations


def run_pytest(repo_dir, nodeids=None, timeout=60, *, template_path):
    site = Path(template_path).resolve(strict=True)
    if not (site / "pytest").is_dir():
        raise ValueError("template_path must contain trusted pytest dependencies")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="5701-api-jail-") as tmp:
        jail = Path(tmp)
        shutil.copytree(
            repo_dir,
            jail / "work",
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
        )
        (jail / "results").mkdir()
        (jail / "args.json").write_text(json.dumps(_nodeids(nodeids)))
        (jail / "runner.py").write_text(RUNNER)
        command = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--clearenv",
            "--cap-drop",
            "ALL",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/bin",
            "/bin",
            "--ro-bind",
            "/lib",
            "/lib",
            "--ro-bind",
            "/lib64",
            "/lib64",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            str(site),
            "/site",
            "--ro-bind",
            str(_find_seccomp()),
            "/sandbox-lib/libseccomp.so.2",
            "--ro-bind",
            str(jail / "runner.py"),
            "/runner.py",
            "--ro-bind",
            str(jail / "args.json"),
            "/runner_args.json",
            "--bind",
            str(jail / "work"),
            "/work",
            "--bind",
            str(jail / "results"),
            "/results",
            "--chdir",
            "/work",
        ]
        for key, value in dict(
            PATH="/usr/bin:/bin",
            HOME="/tmp",
            TMPDIR="/tmp",
            LANG="C.UTF-8",
            LC_ALL="C.UTF-8",
            USER="sandbox",
            LOGNAME="sandbox",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
        ).items():
            command += ["--setenv", key, value]
        command += [
            "/usr/bin/prlimit",
            "--as=2147483648",
            "--cpu=60",
            "--fsize=10485760",
            "--nofile=256",
            "--core=0",
            "/usr/bin/python3.10",
            "-I",
            "-S",
            "-B",
            "-u",
            "/runner.py",
        ]
        result = _capture(command, timeout)
        result["outcomes"], result["node_seconds"] = _outcomes(jail / "results/outcomes.jsonl")
        result.update(
            sandbox="bubblewrap_user_pid_net_namespaces_seccomp_v1",
            selected_nodeids=_nodeids(nodeids),
            wall_seconds=time.monotonic() - start,
            limitations=[
                "Host /usr is read-only visible; no home, credentials or network.",
                "Per-process memory/CPU limits, no aggregate cgroup limit.",
            ],
        )
        return result
