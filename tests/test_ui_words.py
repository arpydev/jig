"""The reply box's server on the `jig ui` page: what a run's session takes, and words sent to it."""
import http.client
import json
import os
import socket
import time
import unittest

from fake_host import write
from test_page_guard_words import PageGuardWords
from test_ui_actions import Page
from test_words import Waiting, setUpModule  # noqa: F401


class Sending(Waiting, Page):
    def start(self, **env):
        self.serve(**{"FAKE_TICKET": "", **env})

    def held(self, **env):
        hold = os.path.join(self.tmp, "go on")
        self.start(FAKE_HOLD=hold, **env)
        self.addCleanup(write, hold, "")
        return lambda: write(hold, "")

    def box(self, run="7"):
        return self.read("GET", f"runs/{run}/words.json")

    def post(self, body, run="7", **headers):
        sent = {"Cookie": self.cookie, "Jig-Action-Key": self.key, **headers}
        connection = http.client.HTTPConnection(self.address, timeout=10)
        connection.request("POST", f"{self.home_page}runs/{run}/words", body=body, headers=sent)
        reply = connection.getresponse()
        said = reply.read().decode()
        connection.close()
        return reply.status, said

    def send(self, words, run="7", **changes):
        question = self.box(run)["question"] or {"launch": self.launch()["id"], "turn": 1}
        return self.post(json.dumps({"words": words, **question, **changes}), run)

    def sent(self, words, **changes):
        status, said = self.send(words, **changes)
        self.assertEqual(status, 200, said)
        return json.loads(said)

    def shown(self):
        return [(m["words"], m["state"]) for m in self.box()["messages"]]

    def called(self, times):
        self.wait_for(lambda: len(self.calls()) == times)


class Box(Sending):
    def test_a_waiting_run_takes_a_reply_to_the_question_shown(self):
        self.start()
        launch = self.launch()["id"]
        self.assertEqual(self.box(), {"takes": "reply", "question": {"launch": launch, "turn": 1},
                                      "session": launch, "why": None, "command": None, "messages": []})

    def test_a_yes_is_passed_on_once_and_approves_nothing(self):
        self.start()
        before, calls = self.state(), len(self.calls())
        self.sent("yes")
        self.ended()
        self.assertEqual(len(self.calls()), calls + 1)
        self.assertIn("\nyes", self.calls()[-1]["prompt"])
        self.assertEqual((self.state()["phase"], self.state()["checkpoint"]), (before["phase"], before["checkpoint"]))
        box = self.box()
        self.assertEqual((box["question"]["turn"], box["messages"]), (2, []))

    def test_a_replaced_question_is_refused_and_nothing_is_sent(self):
        self.start()
        calls = len(self.calls())
        status, said = self.send("why that way?", turn=0)
        self.assertEqual(status, 409)
        self.assertIn("has moved on", said)
        self.assertEqual((len(self.calls()), self.shown()), (calls, []))

    def test_a_run_that_takes_no_words_says_why(self):
        self.start()
        self.set_state(finished="2026-12-31")
        box = self.box()
        self.assertEqual((box["takes"], box["question"], box["command"]), ("no", None, "jig implement 7"))
        self.assertIn("finished", box["why"])
        status, said = self.send("hello")
        self.assertEqual(status, 409)
        self.assertIn("finished", said)

    def test_an_interjection_joins_the_running_turn(self):
        go_on = self.held()
        calls = len(self.calls())
        self.sent("why that way?")
        self.called(calls + 1)
        self.assertEqual(self.box()["takes"], "interject")
        box = self.sent("use the other name")
        self.assertEqual(sorted(m["state"] for m in box["messages"]), ["on its way", "on its way"])
        time.sleep(0.5)
        go_on()
        self.ended()
        self.assertEqual((self.shown(), len(self.calls())), ([], calls + 1))

    def test_an_interjection_clears_once_read_while_the_turn_still_runs(self):
        stay = os.path.join(self.tmp, "stay")
        self.addCleanup(write, stay, "")
        go_on = self.held(FAKE_STAY=stay)
        calls = len(self.calls())
        self.sent("why that way?")
        self.called(calls + 1)
        self.sent("use the other name")
        time.sleep(0.5)
        go_on()
        self.wait_for(lambda: [words for words, _ in self.shown()] == ["why that way?"])
        self.assertEqual(self.box()["takes"], "interject")
        write(stay, "")
        self.ended()


class Kept(Sending):
    def test_words_are_sent_again_once_and_only_if_they_were_not_read(self):
        go_on = self.held()
        calls = len(self.calls())
        on_its_way = self.sent("why that way?")["messages"][0]["id"]
        self.called(calls + 1)
        lost = self.message("lost", state="missed")
        self.assertEqual(self.send("again", replaces=on_its_way)[0], 409)
        self.assertEqual(self.send("lost", replaces=lost)[0], 200)
        self.assertEqual(self.send("lost", replaces=lost)[0], 409)
        self.assertEqual(sorted(words for words, _ in self.shown()), ["lost", "why that way?"])
        go_on()
        self.ended()

    def test_words_of_a_cut_off_turn_stay_over_a_restart_until_sent_again(self):
        self.start(FAKE_CUT="1")
        calls = len(self.calls())
        self.sent("why that way?")
        self.assertFalse(self.ended()["ok"])
        self.stop()
        self.start()
        self.assertEqual((self.shown(), len(self.calls())), ([("why that way?", "not read")], calls + 1))
        old = self.box()["messages"][0]["id"]
        self.sent("why that way?", replaces=old)
        self.ended()
        self.assertEqual((self.shown(), len(self.calls())), ([], calls + 2))


class Shown(Sending):
    def row(self, session, uuid, content):
        row = {"type": "user", "uuid": uuid, "timestamp": "2026-12-01T10:00:00Z", "message": {"content": content}}
        with open(os.path.join(self.env["CLAUDE_CONFIG_DIR"], "projects", "-some-project", f"{session}.jsonl"),
                  "a") as f:
            f.write(json.dumps(row) + "\n")

    def test_words_from_the_page_show_as_the_developers_without_the_launch_lines(self):
        self.start()
        launch, session = self.launch()["id"], self.box()["session"]
        self.sent("why that way?")
        self.ended()
        forged = f"Jig launch {launch}\n\nMy answer:\nnever sent"
        self.row(session, "u1", self.calls()[-1]["prompt"])
        self.row(session, "u2", forged)
        events = self.read("GET", f"runs/7/sessions/{session}.json")["events"]
        self.assertEqual([(event["text"], event.get("author")) for event in events if event["event"] == "message"],
                         [("why that way?", "developer"), (forged, None)])


class Safe(Sending):
    def test_a_send_without_the_second_key_is_refused_with_its_body_unread(self):
        self.start()
        with socket.create_connection(("127.0.0.1", int(self.address.split(":")[1])), timeout=2) as sender:
            sender.sendall(f"POST {self.home_page}runs/7/words HTTP/1.1\r\nHost: {self.address}\r\n"
                           f"Cookie: {self.cookie}\r\nContent-Length: 100\r\n\r\n".encode())
            self.assertIn(b"403", sender.recv(100))

    def test_a_body_that_is_too_large_or_not_words_sends_nothing(self):
        self.start()
        calls = len(self.calls())
        question = self.box()["question"]
        self.assertEqual(self.post(json.dumps({"words": "a" * 70_000, **question}))[0], 413)
        for body in ("", "{", json.dumps(question), json.dumps({"words": "  ", **question})):
            with self.subTest(body=body):
                self.assertEqual(self.post(body)[0], 400)
        self.assertEqual((len(self.calls()), self.shown()), (calls, []))


class Guards(Sending):
    marker_file = PageGuardWords.marker_file
    marker = PageGuardWords.marker
    submit = PageGuardWords.submit
    lifted = PageGuardWords.lifted

    def test_adhoc_sent_from_the_page_lifts(self):
        go_on = self.held()
        calls = len(self.calls())
        self.sent("adhoc")
        self.called(calls + 1)
        self.submit(self.calls()[-1]["prompt"])
        self.assertEqual(self.lifted(), (True, []))
        go_on()
        self.ended()

    def test_words_whose_receipt_cant_be_saved_are_not_passed_on(self):
        go_on = self.held()
        calls = len(self.calls())
        self.sent("why that way?")
        self.called(calls + 1)
        folder = os.path.dirname(self.marker_file())
        os.makedirs(folder, exist_ok=True)
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)
        self.assertEqual(self.send("adhoc")[0], 409)
        self.assertEqual([words for words, _ in self.shown()], ["why that way?"])
        os.chmod(folder, 0o700)
        go_on()
        self.ended()

    def test_ordinary_words_leave_no_receipt(self):
        self.start()
        self.sent("why that way?")
        self.ended()
        self.assertNotIn("receipts", self.marker())


if __name__ == "__main__":
    unittest.main()
