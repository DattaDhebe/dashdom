"""Offline deployment contract checks. No container daemon, Kubernetes client or network."""
import asyncio
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from integrations.cluster import coordinator, worker
from integrations.cluster.deploy import endpoints

CONFIG = HERE / "worker.example.json"
IMAGE = "sha256:" + "1" * 64


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=worker._unique)


def examples():
    # Use an absolute executable path valid on the test platform. Neither
    # program is launched. The endpoints are command vectors, never shell text.
    return (endpoints.docker(CONFIG, IMAGE, executable=sys.executable),
            endpoints.kubernetes("approved", executable=sys.executable))


class DeploymentTests(unittest.TestCase):
    def test_build_context_and_entrypoint(self):
        lines = (HERE / "Dockerfile").read_text(encoding="utf-8").splitlines()
        allowed = (HERE / "Dockerfile.dockerignore").read_text(encoding="utf-8").splitlines()
        self.assertEqual(allowed[0], "**")
        sources = set()
        for line in lines:
            if line.startswith("COPY "):
                sources.update(s for s in line.split()[1:-1] if not s.startswith("--"))
        self.assertEqual(sources, {"LICENSE", "target/release/dashdom", "target/release/THIRD-PARTY-NOTICES.txt",
                                   "integrations/clients/dashdom.py", "integrations/cluster/worker.py",
                                   "integrations/cluster/scheduler.py"})
        self.assertEqual(set(allowed[1:]), {"!" + name for name in sources})
        self.assertEqual([s for s in lines if s.startswith("USER ")], ["USER 65532:65532"])
        self.assertFalse(any(s.startswith(("EXPOSE ", "ADD ", "ENV ")) for s in lines))
        entry, = [json.loads(s.removeprefix("ENTRYPOINT ")) for s in lines if s.startswith("ENTRYPOINT ")]
        self.assertEqual(tuple(entry), endpoints.READ_ONCE)
        self.assertLess(endpoints.TIMEOUT_MS / 1000 + 2, int(entry[2].removesuffix("s")))
        self.assertLess(int(entry[2].removesuffix("s")) + 1, endpoints.TIMEOUT_MS / 1000 + 5)
        for command in (json.loads(s[4:]) for s in lines if s.startswith("RUN [")):
            if "-c" in command:
                compile(command[-1], "Dockerfile", "exec")

    def test_operator_command_limits(self):
        docker, kube = examples()
        self.assertEqual(docker.command[-1], IMAGE)
        self.assertTrue({"-i", "--rm", "--read-only", "--cap-drop=ALL", "--pids-limit=64", "--cpus=1",
                         "--memory=256m", "--memory-swap=256m", "--network=none", "--log-driver=none",
                         "--pull=never", "--security-opt=no-new-privileges=true"} <= set(docker.command))
        mount, = [s for s in docker.command if s.startswith("--mount=")]
        self.assertTrue(mount.endswith(",dst=/etc/dashdom/worker.json,readonly"))
        self.assertEqual(kube.command[1:9], ("--context=approved", "--namespace=dashdom-workers",
                                             "exec", "-i", "pod/dashdom-reader-a", "-c", "reader", "--"))
        self.assertEqual(kube.command[9:], endpoints.READ_ONCE)
        for endpoint in (docker, kube):
            self.assertNotIn("-t", endpoint.command)
            self.assertNotIn("--tty", endpoint.command)
        with self.assertRaises(ValueError):
            endpoints.docker(CONFIG, IMAGE, network="host", executable=sys.executable)
        with self.assertRaises(ValueError):
            endpoints.docker(CONFIG, "reader:latest", executable=sys.executable)
        with self.assertRaises(ValueError):
            endpoints.kubernetes("", executable=sys.executable)

    def test_pod_and_closed_network_policy(self):
        pod, deny = load(HERE / "pod.json"), load(HERE / "deny-network.json")
        self.assertEqual((pod["kind"], deny["kind"]), ("Pod", "NetworkPolicy"))
        self.assertEqual(pod["metadata"]["name"], "dashdom-reader-a")
        self.assertEqual(pod["metadata"]["namespace"], "dashdom-workers")
        self.assertEqual(deny["metadata"]["namespace"], pod["metadata"]["namespace"])
        self.assertEqual(deny["spec"], dict(podSelector={"matchLabels": pod["metadata"]["labels"]},
                                            policyTypes=["Ingress", "Egress"], ingress=[], egress=[]))
        spec = pod["spec"]
        self.assertFalse({"hostNetwork", "hostPID", "hostIPC", "initContainers"} & spec.keys())
        self.assertEqual(spec["restartPolicy"], "Never")
        self.assertIs(spec["automountServiceAccountToken"], False)
        self.assertIs(spec["enableServiceLinks"], False)
        self.assertEqual(spec["securityContext"], dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                                                       seccompProfile={"type": "RuntimeDefault"}))
        container, = spec["containers"]
        self.assertFalse({"ports", "env", "envFrom", "stdin", "tty"} & container.keys())
        self.assertEqual(container["imagePullPolicy"], "Never")
        self.assertEqual(container["securityContext"], dict(readOnlyRootFilesystem=True,
                         allowPrivilegeEscalation=False, capabilities={"drop": ["ALL"]}))
        self.assertEqual(container["resources"]["limits"],
                         {"cpu": "1", "memory": "256Mi", "ephemeral-storage": "32Mi"})
        volume, = spec["volumes"]
        self.assertEqual(volume, dict(name="policy", configMap={"name": "dashdom-team-run1", "defaultMode": 292}))
        self.assertEqual(container["volumeMounts"], [dict(name="policy", mountPath="/etc/dashdom", readOnly=True)])
        compile(container["command"][-1], "pod.json", "exec")

    def test_claim_and_eof_with_the_real_worker_parser(self):
        config = load(CONFIG)
        self.assertEqual(config["resources"], {"guide": "https://docs.example.invalid/start"})
        data = dict(title="Fixture", status=200, text="Sample", limited=False)
        response = json.dumps(dict(ok=True, results=[dict(id=1, data=data)])).encode()
        for endpoint in examples():
            async def exchange(command, request, seconds):
                self.assertEqual(command, endpoint.command)
                self.assertEqual(seconds, 35)
                self.assertNotIn(b"https://", request)
                source, sink = BytesIO(request + b"\n"), BytesIO()
                options = list(endpoints.READ_ONCE[-4:])
                options[1], options[3] = str(CONFIG), sys.executable
                with patch.object(worker, "_read", return_value=response) as read:
                    self.assertEqual(worker.main(options, source, sink), 0)
                    self.assertEqual(read.call_args.args[1:3],
                                     ("https://docs.example.invalid", config["resources"]["guide"]))
                return sink.getvalue().removesuffix(b"\n")

            service = coordinator.Coordinator(
                revision=config["revision"], endpoints={"slot_a": endpoint},
                workspaces={"team": dict(resources=config["resources"], roles={"agent": "reader"}, quota=2, active=1)},
                concurrency=1, timeout_ms=endpoints.TIMEOUT_MS,
            )
            service.submit("team", "agent", "example", config["revision"], "guide")
            with patch.object(coordinator, "_exchange", exchange):
                self.assertEqual(asyncio.run(service.dispatch())["done"], 1)
            self.assertEqual(service.get("team", "agent", "example")["reply"], json.loads(response))


if __name__ == "__main__":
    unittest.main()
