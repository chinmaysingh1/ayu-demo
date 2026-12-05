"""A stand-in model that answers like a perfect one, shared by the pytest suite and
scripts/ui_test_server.py (the iOS UI tests), so the two cannot drift apart."""
import json
import random

import ayu_datagen as dg
import ayu_engine as ae
from app.model import StubBackend


class Oracle(StubBackend):
    """Answers like a perfect model: the synthetic patient's own target JSON for this question."""

    def __init__(self, version: str = "oracle"):
        super().__init__(reply=self._reply, version=version)
        self.rng = random.Random(7)

    def _reply(self, turn, lang, audio):
        ex = dg.make_example(turn, lang, self.rng, i=self.rng.randrange(1000)) or \
            dg.make_example(turn, "en", self.rng, i=self.rng.randrange(1000))
        if ex is None:
            return json.dumps({"transcript": "", "status": "unclear", "selected": [], "values": {}, "other_findings": []})
        utt, gold = ex
        return ae.target_json(utt, gold["status"], gold["selected"], gold["values"], gold["other_findings"])
