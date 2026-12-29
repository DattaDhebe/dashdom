"""Operator-selected per-worker ceilings for native resource policies."""
import argparse
from dataclasses import dataclass


MAX_CPU_SECONDS = 120
WINDOWS_MEMORY_MIB = 768
LINUX_MEMORY_MIB = 1024


@dataclass(frozen=True)
class Budget:
    cpu_seconds: int
    memory_mib: int | None

    @property
    def memory_bytes(self):
        if self.memory_mib is None:
            raise ValueError("This worker policy has no memory ceiling")
        return self.memory_mib * 1024 ** 2


def resolve_budget(*, windows_job=False, linux_sandbox=False, isolated_reads=False, macos_limits=False,
                   cpu_seconds=None, memory_mib=None):
    """Reject unsupported options before allocating a slot or launching a child."""
    linux = linux_sandbox or isolated_reads
    if sum(map(bool, (windows_job, linux, macos_limits))) > 1:
        raise ValueError("Choose one native worker policy")
    if not windows_job and not linux and not macos_limits:
        if cpu_seconds is not None or memory_mib is not None:
            raise ValueError("Worker budgets require --windows-job, --linux-sandbox, "
                             "--isolated-reads or --macos-limits")
        return None
    if cpu_seconds is None:
        cpu_seconds = MAX_CPU_SECONDS
    if type(cpu_seconds) is not int or not 1 <= cpu_seconds <= MAX_CPU_SECONDS:
        raise ValueError(f"--cpu-seconds must be between 1 and {MAX_CPU_SECONDS}")
    if macos_limits:
        if memory_mib is not None:
            raise ValueError("--memory-mib is unavailable with --macos-limits")
        return Budget(cpu_seconds, None)
    maximum = WINDOWS_MEMORY_MIB if windows_job else LINUX_MEMORY_MIB
    if memory_mib is None:
        memory_mib = maximum
    if type(memory_mib) is not int or not 64 <= memory_mib <= maximum:
        raise ValueError(f"--memory-mib must be between 64 and {maximum}")
    return Budget(cpu_seconds, memory_mib)


class _Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            raise argparse.ArgumentError(self, "Specify each worker budget only once")
        setattr(namespace, self.dest, values)


def add_budget_arguments(parser):
    parser.add_argument("--cpu-seconds", type=int, action=_Once,
                        help="Per-worker CPU time, 1-120 seconds (user time on Windows)")
    parser.add_argument("--memory-mib", type=int, action=_Once,
                        help="Per-worker limit, 64-768 MiB commit on Windows or 64-1024 MiB address space on Linux")
