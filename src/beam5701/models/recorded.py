"""Return only the recorded response to an exactly matching, regenerated prompt."""

from ..io import check


class Recorded:
    def __init__(self, trace, models, tokenizer_dir):
        from tokenizers import Tokenizer

        self.trace = trace
        self.models = models
        self.encoders = {
            k: Tokenizer.from_file(str(tokenizer_dir / v["tokenizer"])) for k, v in models.items()
        }
        self.seen = set()

    def count(self, model, system, prompt):
        return (
            int(
                len(
                    self.encoders[model]
                    .encode(system + "\n" + prompt, add_special_tokens=False)
                    .ids
                )
                * 1.15
            )
            + 256
        )

    def call(self, ref, model, system, message, stage, limit, spent):
        item = self.trace.calls[ref]
        orig = self.trace.requests[item["request_id"]]["request"]
        check(
            ref not in self.seen
            and orig["model"] == self.models[model]["id"]
            and stage == item["stage"],
            "Wrong provider or step " + ref,
        )
        check(
            orig["max_tokens"] == limit
            and orig["messages"]
            == [dict(role="system", content=system), dict(role="user", content=message)],
            "Regenerated prompt diverged: " + ref,
        )
        self.seen.add(ref)
        return dict(item, seconds=0, quota_wait_seconds=0)
