"""An in-memory tracker that implements the ticket-rounds tracker contract.

It is the reference for what an adapter must return, and the double the
tests use. Operations it does not "support" raise Unsupported, which is
what the core turns into a manual step in the report.
"""

import itertools
import os

CONTRACT = ("list_mine", "get", "set_state", "comment", "add_label", "link_pr", "attach", "whoami")


class Unsupported(Exception):
    pass


class FakeTracker:
    def __init__(self, me="dev", capabilities=CONTRACT, states=("Todo", "In Progress", "In Review", "Done", "Blocked")):
        self.me = me
        self.capabilities = tuple(capabilities)
        self.states = tuple(states)
        self.tickets = {}
        self._ids = itertools.count(1)

    # -- test setup ---------------------------------------------------------
    def seed(self, key, title, state="Todo", assignee=None, labels=(), description="", assignees=None):
        assignees = list(assignees or [assignee or self.me])
        self.tickets[key] = {"key": key, "title": title, "description": description, "state": state,
                             "assignee": assignees[0], "assignees": assignees, "labels": list(labels),
                             "url": "tracker://ticket/%s" % key, "comments": [], "attachments": [], "prs": []}

    def _need(self, op):
        if op not in self.capabilities:
            raise Unsupported(op)

    def _ticket(self, key):
        if key not in self.tickets:
            raise KeyError("no ticket %s" % key)
        return self.tickets[key]

    # -- contract -----------------------------------------------------------
    def list_mine(self, states):
        self._need("list_mine")
        return [{k: t[k] for k in ("key", "title", "state", "labels", "url")}
                for t in self.tickets.values() if self.me in t["assignees"] and t["state"] in states]

    def get(self, key):
        self._need("get")
        t = self._ticket(key)
        return {**{k: t[k] for k in ("key", "title", "description", "state", "labels", "assignee", "url")},
                "comments": [dict(c) for c in t["comments"]],
                "attachments": [dict(a) for a in t["attachments"]]}

    def set_state(self, key, state):
        self._need("set_state")
        if state not in self.states:
            raise ValueError("unknown state %s" % state)
        self._ticket(key)["state"] = state

    def comment(self, key, body):
        self._need("comment")
        if not body.strip():
            raise ValueError("empty comment")
        self._ticket(key)["comments"].append({"id": next(self._ids), "author": self.me, "body": body})

    def add_label(self, key, label):
        self._need("add_label")
        labels = self._ticket(key)["labels"]
        if label not in labels:
            labels.append(label)

    def link_pr(self, key, url):
        self._need("link_pr")
        t = self._ticket(key)
        if url not in t["prs"]:
            t["prs"].append(url)
            t["attachments"].append({"name": "Pull request", "url": url})

    def attach(self, key, path, title):
        self._need("attach")
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        self._ticket(key)["attachments"].append({"name": title, "url": "tracker://file/%s" % os.path.basename(path)})

    def whoami(self):
        self._need("whoami")
        return {"user": self.me}

    def snapshot(self, keys=None):
        """The {"KEY": {"state": ...}} shape journal.py resume --reconcile reads."""
        return {k: {"state": t["state"]} for k, t in self.tickets.items() if keys is None or k in keys}
