from harness.loop import AgentRun
from harness.model import ModelReply


class ScriptedModel:
    """Test double: plays back fixed replies and records what it was shown."""
    name = "scripted"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def status(self):
        return {"reachable": True, "version": "test", "threads": 1, "loaded": []}

    def chat(self, messages, tools):
        self.seen.append((messages, tools))
        return self.replies.pop(0)


def say(text):
    return ModelReply(text)


def call(name, **arguments):
    return ModelReply("", [{"name": name, "arguments": arguments}])


def start(db, *replies, request="hello", approve=None, **options):
    """Run the agent for customer C001. Returns (result, events, model, approval requests)."""
    events, asked = [], []
    model = ScriptedModel(*replies)

    def ask_human(tool, args, reason):
        asked.append((tool, args))
        assert approve is not None, "the harness asked for approval unexpectedly"
        return approve

    run = AgentRun(db, db.customer("C001"), model, events.append, ask_human, **options)
    return run.run(request), events, model, asked


def types(events):
    return [e["type"] for e in events]
