import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

import desktop_search
from jobs import JobStore
from store import MessageStore


class SearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.messages = MessageStore(str(Path(tmp.name) / 'messages.jsonl'))
        self.jobs = JobStore(str(Path(tmp.name) / 'jobs.json'))
        app = FastAPI()
        desktop_search.install(app, lambda req: req.headers.get("x-session-token") == "test",
                               lambda: self.messages, lambda: self.jobs)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.messages.add("Sam", "Needle", channel="work", timestamp=100, _bulk=True)
        self.messages.add("Raj", "Needle `sample`", attachments=[{"name": "abc.py"}], timestamp=200, _bulk=True)
        self.jobs.create("Needle task", "task", "work", "Sam", created_at=300)
        self.jobs.add_message(1, "Raj", "needle", timestamp=400)

    def query(self, **params):
        response = self.client.get('/api/search', params=params, headers={"x-session-token": "test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_local_filters(self):
        self.assertEqual(self.client.get('/api/search').status_code, 403)
        self.assertEqual([m["timestamp"] for m in self.query(q="NEEDLE")["results"]], [400, 300, 200, 100])
        self.assertEqual(len(self.query(q="abc.py", agent="@raj", channel="#general", code=True,
                                        file=True, start=200, end=201)["results"]), 1)
        self.assertFalse(self.query(q="needle", end=100)["results"])
        self.assertEqual(self.query(scope="chat", channel="work")["results"][0]["id"], 0)
        self.assertEqual(self.query(scope="jobs", agent="raj")["results"][0]["job_id"], 1)
        self.jobs.delete_message(1, 0)
        self.assertFalse(self.query(scope="jobs", agent="raj")["results"])

    def test_cap(self):
        for i in range(80):
            self.messages.add("Raj", "a"*500, timestamp=i, _bulk=True)
        hits = self.query(q="aaa")
        self.assertTrue(hits["more"])
        self.assertEqual(len(hits["results"]), 50)
        self.assertLess(len(hits["results"][0]["excerpt"]), 330)
