"""B15 flake: Supabase answers 429 on /auth/v1/verify when browser runs come close together, and the flow used to fail.
submit_code must wait out a 429 and press Sign in again, and must not hide a real failure."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser"))
import flows  # noqa: E402
from chrome import Failed  # noqa: E402


class FakeTab:
    def __init__(self, answers):
        self.answers, self.requests, self.signed_in, self.clicks = list(answers), [], False, 0

    def fill(self, sel, value):
        pass

    def click(self, sel):
        self.clicks += 1
        status = self.answers.pop(0)
        self.requests.append(("https://x.supabase.co/auth/v1/verify", status, "application/json"))
        self.signed_in = status == 200

    def eval(self, js):
        return self.signed_in

    def wait(self, js, timeout, what):
        if not self.signed_in:
            raise Failed(what)


class SubmitCode(unittest.TestCase):
    def run_it(self, answers):
        run = flows.Run.__new__(flows.Run)
        run.tab = FakeTab(answers)
        with mock.patch.object(flows.time, "sleep"):
            run.submit_code("123456", "a signed-in player")
        return run.tab

    def test_waits_out_a_429(self):
        self.assertEqual(self.run_it([429, 429, 200]).clicks, 3)

    def test_plain_success_presses_once(self):
        self.assertEqual(self.run_it([200]).clicks, 1)

    def test_real_failure_is_not_retried(self):
        tab = FakeTab([400])
        run = flows.Run.__new__(flows.Run)
        run.tab = tab
        with mock.patch.object(flows.time, "sleep"), mock.patch.object(flows.time, "time", side_effect=[0, 0, 100, 100, 100]):
            with self.assertRaises(Failed):
                run.submit_code("123456", "a signed-in player")
        self.assertEqual(tab.clicks, 1)


if __name__ == "__main__":
    unittest.main()
