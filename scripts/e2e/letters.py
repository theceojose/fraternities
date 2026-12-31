# Run by odoo-bin shell in the database of the lodge: letters that somebody who
# had stolen its key, or a system with a fault, could write.
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

from odoo.addons.fraternity_exchange import envelope

env = env  # noqa: F821, PLW0127
peer = env["fraternity.peer"].search([("role", "=", "superior")])
Message = env["fraternity.exchange.message"]


def letter(kind="request.cancel", payload=None, change=None, **options):
    text = envelope.build(peer.local_uuid, peer.remote_uuid, kind, payload if payload is not None else {"uuid": str(uuid.uuid4())}, **options)
    if change:
        data = json.loads(text)
        data.update(change)
        text = envelope.canonical(data)
    return peer._sign_letter(text)


old = (datetime.now(UTC) - timedelta(seconds=envelope.WINDOW + 60)).strftime("%Y-%m-%dT%H:%M:%SZ")
future = (datetime.now(UTC) + timedelta(seconds=envelope.WINDOW + 60)).strftime("%Y-%m-%dT%H:%M:%SZ")
last = env["fraternity.return"].search([("state", "=", "accepted"), ("type", "=", "movements")], order="id desc", limit=1)
movements = last._to_payload()
again = {**movements, "uuid": str(uuid.uuid4()), "series": str(uuid.uuid4()), "revision": 1}
result = {
    "expired": letter(change={"date": old}),
    "future": letter(change={"date": future}),
    "wrong recipient": letter(change={"recipient": str(uuid.uuid4())}),
    "another sender inside": letter(change={"sender": str(uuid.uuid4())}),
    "a document that only comes down": letter("register", {"members": []}),
    "an unknown document": letter("res.users", {"login": "admin"}),
    "fields that were not asked for": letter("request.cancel", {"uuid": str(uuid.uuid4()), "vote": "yes"}),
    "a list of another type": letter("return", {**again, "type": "officers"}),
    "a movement twice": letter("return", again),
}
# The same document, signed ten times.
request = env["fraternity.request"].new({"body_id": peer.body_id.id, "kind": "other", "reason": "Ten times", "deadline": "2030-01-01"})
payload = {**request._to_payload(), "uuid": str(uuid.uuid4()), "reference": "S/10", "sent_date": "2026-01-02 10:00:00"}
identifier = str(uuid.uuid4())
result["parallel"] = [letter("request", payload, identifier=identifier) for _index in range(10)]
with open(os.path.join(os.environ["WORK"], "letters.json"), "w") as output:
    json.dump(result, output)
