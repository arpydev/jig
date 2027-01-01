"""Tests for the fake host itself: one left waiting when its test ends leaves too, so no process outlives the tests."""
import json
import os
import subprocess
import unittest

from fake_host import Project


class Waiting(Project):
    def leaves(self, wait, *args, prompt=""):
        folder = os.path.join(self.tmp, "gone")
        os.makedirs(folder)
        host = subprocess.Popen([os.path.join(self.bin, "claude"), "-p", "--session-id", "one", *args],
                                cwd=self.root, env={**self.env, wait: os.path.join(folder, "release")}, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(host.communicate)
        self.addCleanup(host.kill)
        host.stdin.write(prompt)
        host.stdin.close()
        host.stdin = None
        self.wait_for(self.calls)
        with self.assertRaises(subprocess.TimeoutExpired, msg="it never waited"):
            host.wait(timeout=0.5)
        os.rmdir(folder)
        self.assertEqual(host.wait(timeout=5), 1)

    def test_a_held_host_leaves_with_its_folder(self):
        self.leaves("FAKE_HOLD")

    def test_a_host_staying_mid_turn_leaves_with_its_folder(self):
        said = {"type": "user", "message": {"role": "user", "content": "go"}}
        self.leaves("FAKE_STAY", "--input-format", "stream-json", prompt=json.dumps(said) + "\n")


if __name__ == "__main__":
    unittest.main()
