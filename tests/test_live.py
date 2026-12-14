"""A real watch process, driven by other CLI processes in a disposable directory."""

import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest


class WatchTest(unittest.TestCase):
    def test_live_switch(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, "DAILIES_DB": folder + "/local.db", "NO_COLOR": "1"}
            cli = [sys.executable, "-B", "-m", "dailies"]

            def cmd(*args):
                subprocess.run(cli + list(args), env=env, check=True, capture_output=True, timeout=5)

            cmd("plan", "A", "Door", "--project", "Alpha")
            cmd("plan", "B", "Window", "--project", "Beta")
            cmd("plan", "C", "OutsideFilter", "--project", "Gamma")
            master, slave = pty.openpty()
            proc = subprocess.Popen(
                cli + ["watch", "--project", "Alpha", "--project", "Beta"],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                env=env,
            )
            os.close(slave)

            def until(needle):
                stream = b""
                stop = time.monotonic() + 5
                while needle not in stream and time.monotonic() < stop:
                    if select.select([master], [], [], 0.3)[0]:
                        chunk = os.read(master, 65536)
                        if not chunk:
                            break
                        stream += chunk
                self.assertTrue(needle in stream, (needle, stream[-900:]))
                self.assertNotIn(b"OutsideFilter", stream)
                return stream

            try:
                until(b"2 features")
                cmd("begin", "A", "draft-plan", "--agent", "one")
                until(b"draft-plan")
                cmd("begin", "B", "test-glass", "--agent", "two")
                until(b"test-glass")
                cmd("pause", "A")
                until(b"PAUSED")
                os.write(master, b"\t")
                until(b"WORKFLOW")
                os.write(master, b"2")
                until(b"ACTIVITY")
                cmd("resume", "A")
                cmd("end", "A", "draft-plan", "ok", "--agent", "one")
                until(b" ok ")
                os.write(master, b"3")
                until(b"TODAY")
                os.write(master, b"4")
                until(b"TIMELINE")
                os.write(master, b"5")
                until(b"PULL REQUESTS")
                cmd("pr", "A", "team/ui#19", "review", "--user", "Pat")
                until(b"team/ui#19")
                os.write(master, b"7")
                until(b"DELIVERY STAGES")
                cmd("stages", "A", "Build", "Release")
                until(b"Release")
                os.write(master, b"8")
                until(b"AGENT SESSIONS")
                cmd("session", "A", "start", "project-run")
                until(b"project-run")
                os.write(master, b"6")
                until(b"NEEDS ATTENTION")
                cmd("pr", "A", "team/ui#19", "changes")
                until(b"Changes requested")
                os.write(master, b"0")
                until(b"2 features")
                os.write(master, b"q")
                # The terminal driver drains pending output before restoring its mode.
                until(b"\033[?1049l")
                self.assertEqual(proc.wait(timeout=3), 0)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=4)
                os.close(master)
