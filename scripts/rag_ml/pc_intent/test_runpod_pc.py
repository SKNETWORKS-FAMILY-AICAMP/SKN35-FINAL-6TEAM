"""Offline Runpod checks with synthetic files and mocked network access."""

import hashlib
import io
import json
import os
import shlex
import subprocess
import sys
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import runpod_pc as client
import runpod_worker as worker
import serve_intent
from run import PROMPTS, digest, dumps


class RunpodTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(client, "ROOT", self.root))
        self.enterContext(patch.object(client, "OUTPUT", self.root / "out"))
        self.pod = {
            "id": "fixture",
            "gpu": {"id": "test"},
            "dataCenterId": "test",
            "status": "RUNNING",
            "mounts": {"global": [{"path": "/workspace"}]},
            "ssh": {"direct": {"username": "root", "host": "1.1.1.1", "port": 2222}},
        }
        self.config = {"RUNPOD_API_KEY": "fixture", "BUILDWISE_PC_RELEASE": "e" * 64}

    def bundle(self):
        for name in client.SOURCES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"# Synthetic source")
        revision = "a" * 40
        self.base = self.root / "var/buildwise-interior/llama-sft/base" / revision
        self.base.mkdir(parents=True)
        for name in worker.BASE_FILES:
            (self.base / name).write_bytes(b"synthetic")
        data = self.root / "intent-v5"
        run = data / "runs/pc-v5"
        adapter = run / "adapter"
        adapter.mkdir(parents=True)
        (adapter / ".env").write_bytes(b"never-copy")
        (run / "inference.jsonl").write_bytes(b"never-copy")
        (data / "train.jsonl").write_bytes(b"never-copy")
        (data / "manifest.json").write_text(dumps({"dataset": data.name}), "utf8")
        cfg = {
            "quantized_model": "fixture",
            "revision": revision,
            "system": PROMPTS,
            "input_sha256": [{"file": "manifest.json", "sha256": digest(data / "manifest.json")}],
        }
        (run / "run.json").write_text(dumps(cfg), "utf8")
        (adapter / "adapter_config.json").write_text(
            dumps({"revision": revision, "base_model_name_or_path": "fixture"}), "utf8"
        )
        weights = adapter / "adapter_model.safetensors"
        weights.write_bytes(b"fixture")
        (run / "complete.json").write_text(
            dumps({"step": 1, "total": 1, "adapter_sha256": digest(weights)}), "utf8"
        )
        self.enterContext(patch.object(serve_intent, "DATA", data))
        self.check = self.enterContext(patch.object(serve_intent, "check"))
        return client.pack()

    def test_bundle_is_reproducible_and_excludes_training_data(self):
        path = self.bundle()
        self.check.assert_called_once_with(self.root / "intent-v5")
        self.assertEqual(path, client.pack())
        self.assertNotIn(b"never-copy", path.read_bytes())
        extracted = self.root / "release"
        with zipfile.ZipFile(path) as z:
            self.assertEqual(len(z.namelist()), 10)
            z.extractall(extracted)
        with patch.object(worker, "urlopen") as network:
            worker.verify_files(extracted, self.base, "fixture", "a" * 40)
            network.assert_not_called()
        (extracted / "pc-v5/adapter/adapter_model.safetensors").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "어댑터"):
            worker.verify_files(extracted, self.base, "fixture", "a" * 40)
        (self.root / "intent-v5/runs/pc-v5/adapter/adapter_model.safetensors").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "체크섬"):
            client.pack()

    def test_mismatched_base_download_never_reaches_the_volume(self):
        extracted = self.root / "release"
        with zipfile.ZipFile(self.bundle()) as z:
            z.extractall(extracted)
        empty = self.root / "cache"
        with (
            patch.object(worker, "urlopen", return_value=io.BytesIO(b"wrong")),
            self.assertRaisesRegex(ValueError, "SHA-256"),
        ):
            worker.verify_files(extracted, empty, "fixture", "a" * 40, download=True)
        self.assertEqual(list(empty.iterdir()), [])

    def test_upload_and_launch_over_local_pipes_verify_bytes(self):
        # Run the actual remote entrypoint in a temporary directory without SSH or a GPU.
        store = self.root / "volume"
        source = client.REMOTE.replace("'/workspace/buildwise-pc'", repr(str(store)))
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as z:
            z.writestr(f"{client.PC}/runpod_worker.py", "print('fixture worker')")
        release = hashlib.sha256(blob.getvalue()).hexdigest()

        def invoke(action, data=None):
            return subprocess.run(
                [sys.executable, "-B", "-c", source, action, release],
                input=data,
                capture_output=True,
                check=False,
                timeout=20,
            )

        self.assertNotEqual(invoke("deploy", b"wrong").returncode, 0)
        self.assertFalse(store.exists())
        self.assertEqual(invoke("deploy", blob.getvalue()).returncode, 0)
        self.assertIn(b"fixture worker", invoke("connect").stdout)
        (store / f"{release}.zip").write_bytes(b"changed")
        self.assertNotEqual(invoke("connect").returncode, 0)
        self.assertNotEqual(invoke("deploy", blob.getvalue()).returncode, 0)

    def test_read_only_status_and_no_auto_start(self):
        self.pod["status"] = "EXITED"
        with (
            patch.object(client, "api", return_value={"pods": [self.pod]}) as api,
            patch.object(client.subprocess, "run") as ssh,
        ):
            client.execute("status", self.config)
            with self.assertRaisesRegex(ValueError, "자동"):
                client.execute("connect", self.config)
            self.assertEqual([c.args for c in api.call_args_list], [("fixture", "pods")] * 2)
            ssh.assert_not_called()

    def test_no_guess_for_ambiguous_pods_or_missing_host_key(self):
        with (
            patch.object(client, "api", return_value={"pods": [self.pod, self.pod]}),
            self.assertRaisesRegex(ValueError, "RUNPOD_POD_ID"),
        ):
            client.execute("connect", self.config)
        with (
            patch.object(
                client, "api", side_effect=[{"pods": [self.pod]}, {"stdout": "", "exitCode": 1}]
            ),
            patch.object(client.subprocess, "run") as ssh,
            self.assertRaisesRegex(ValueError, "공개 키"),
        ):
            client.execute("connect", self.config)
        ssh.assert_not_called()

    def test_ssh_uses_only_loopback_and_never_forwards_api_credentials(self):
        host_key = {
            "stdout": "ssh-ed25519 " + "a" * 68,
            "exitCode": 0,
            "timedOut": False,
            "truncated": False,
        }
        self.config["RUNPOD_API_KEY"] = "hidden-test-value"
        with (
            patch.dict(os.environ, self.config),
            patch.object(client, "api", side_effect=[{"pods": [self.pod]}, host_key]) as api,
            patch.object(client.subprocess, "run") as ssh,
        ):
            client.execute("connect", self.config)
            args = ssh.call_args.args[0]
            self.assertIn("127.0.0.1:18762:127.0.0.1:18762", args)
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertNotIn("hidden-test-value", " ".join(args))
            self.assertNotIn("RUNPOD_API_KEY", ssh.call_args.kwargs["env"])
            self.assertEqual(api.call_args.args[1], "pods/fixture/exec")
            self.assertEqual(shlex.split(args[-1])[-2:], ["connect", "e" * 64])

    def test_api_does_not_follow_redirects_or_log_the_response_body(self):
        with patch.object(client, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 302
            with self.assertRaisesRegex(ValueError, "302"):
                client.api("fixture", "pods")
            connection.assert_called_once_with("api.runpod.io", timeout=25)
            response.read.assert_not_called()

    def test_probe_uses_backend_and_rejects_model_switch(self):
        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[3] / "backend"), *sys.path]
        ):
            import blind

        with (
            patch.dict(os.environ),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(blind.intent, "_worker") as call,
            self.assertRaisesRegex(ValueError, "변경"),
        ):
            model = "v5/pc-v5"
            identity = {"model": model, "revision": "a" * 40, "adapter_sha256": "b" * 64}
            call.side_effect = [
                json.dumps(identity),
                dumps(
                    {
                        "intent": "build",
                        "ask": None,
                        "query": "",
                        "plan": {"intent": "build"},
                        "model": model,
                    }
                ),
                dumps({**identity, "adapter_sha256": "c" * 64}),
            ]
            client.probe()
