"""Explicitly opted-in provider. Never import this module for offline replay."""

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path

from tokenizers import Tokenizer

from ..io import save


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class TokenRateLimiter:
    """Shared across worker threads; reserve output until authoritative usage arrives."""

    def __init__(self, tokens_per_minute=35000):
        self.limit = tokens_per_minute
        self.lock = threading.Lock()
        self.entries = deque()
        self.cooldown_until = 0

    def acquire(self, amount, deadline):
        if amount > self.limit:
            raise ValueError("Request reservation exceeds client TPM limit")
        while True:
            with self.lock:
                now = time.monotonic()
                while self.entries and self.entries[0]["time"] <= now - 62:
                    self.entries.popleft()
                if (
                    now >= self.cooldown_until
                    and sum(row["tokens"] for row in self.entries) + amount <= self.limit
                ):
                    entry = dict(time=now, tokens=amount)
                    self.entries.append(entry)
                    return entry
                delay = max(
                    0.1,
                    self.cooldown_until - now,
                    self.entries[0]["time"] + 62 - now if self.entries else 0,
                )
            if deadline is not None and time.monotonic() + delay >= deadline:
                raise TimeoutError("Online deadline would expire while waiting for API quota")
            time.sleep(min(delay, 30))

    def finish(self, entry, tokens, rate_limited=False):
        with self.lock:
            entry["tokens"] = tokens
            if rate_limited:
                self.cooldown_until = max(self.cooldown_until, time.monotonic() + 62)


class BudgetStop(RuntimeError):
    pass


class TransportError(RuntimeError):
    pass


class Meter:
    def __init__(self, root, limit_cny):
        self.root, self.limit = Path(root), limit_cny
        self.lock = threading.Lock()
        self.committed = self.reserved = 0.0
        for path in self.root.rglob("api_call.json"):
            row = json.loads(path.read_text())
            self.committed += row.get(
                "cost_cny",
                row.get(
                    "unknown_usage_reserved_cny",
                    row.get("reserved_cny", 0) if row.get("submitted") else 0,
                ),
            )

    def acquire(self, amount):
        with self.lock:
            if self.committed + self.reserved + amount > self.limit:
                raise BudgetStop("batch_cny_limit")
            self.reserved += amount

    def finish(self, reservation, charge):
        with self.lock:
            self.reserved -= reservation
            self.committed += charge
            save(
                self.root / "meter.json",
                dict(
                    charged_or_reserved_unknown_cny=self.committed,
                    inflight_reservations_cny=self.reserved,
                    limit_cny=self.limit,
                ),
            )


class Client:
    def __init__(self, root, limit_cny, models, tokenizer_dir):
        self.models = models
        self.root = Path(root)
        self.key = os.environ["SILICONFLOW_API_KEY"]
        self.meter = Meter(root, limit_cny)
        self.tokenizers = {
            name: Tokenizer.from_file(str(tokenizer_dir / row["tokenizer"]))
            for name, row in self.models.items()
        }
        self.limiters = {name: TokenRateLimiter(35000) for name in self.models}
        self.opener = urllib.request.build_opener(NoRedirect)

    def count(self, model, system, prompt):
        # Provider templates are not published. Reserve 15% plus 256 tokens;
        # record actual API counts and reject over-reservation before using output.
        count = len(
            self.tokenizers[model].encode(system + "\n" + prompt, add_special_tokens=False).ids
        )
        return int(count * 1.15) + 256

    def call(
        self,
        folder,
        model,
        system,
        prompt,
        stage,
        spent,
        cap,
        max_output=4096,
        thinking=False,
        thinking_budget=4096,
    ):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=False)
        path = folder / "api_call.json"
        incoming = self.count(model, system, prompt)
        reasoning_cap = thinking_budget if thinking else 0
        if incoming > 22000 or incoming + max_output + reasoning_cap + spent > cap:
            raise BudgetStop("trajectory_token_reservation")
        config = self.models[model]
        # The integration pilot exceeded 150/240 s on V3.2. A non-streaming
        # response includes the entire reasoning and answer before returning.
        timeout_seconds = 900 if thinking else (600 if model == "v32" else 150)
        reservation = (
            incoming * config["prices"][0] + (max_output + reasoning_cap) * config["prices"][1]
        ) / 1e6
        payload = dict(
            model=config["id"],
            messages=[dict(role="system", content=system), dict(role="user", content=prompt)],
            max_tokens=max_output,
            stream=False,
        )
        if model == "qwen":
            if thinking:
                raise ValueError("Qwen3-Coder-30B is non-thinking")
            payload.update(temperature=0.7, top_p=0.8, top_k=20)
        else:
            payload["enable_thinking"] = thinking
            if thinking:
                payload["thinking_budget"] = thinking_budget
        record = dict(
            status="prepared",
            stage=stage,
            model=config["id"],
            request=payload,
            proposed_input_tokens=incoming,
            reserved_cny=reservation,
            spent_before=spent,
            cumulative_token_cap=cap,
            submitted=False,
            attempts=[],
            token_accounting_complete=False,
            thinking=thinking,
            thinking_budget=reasoning_cap,
            timeout_seconds=timeout_seconds,
            tokenizer_sha256=hashlib.sha256(Path(config["tokenizer"]).read_bytes()).hexdigest(),
        )
        save(path, record)
        self.meter.acquire(reservation)
        started = time.monotonic()
        charge, waiting, admission = 0.0, 0.0, None
        try:
            for attempt in range(5):
                before = time.monotonic()
                admission = self.limiters[model].acquire(
                    incoming + max_output + reasoning_cap, started + 1800
                )
                waiting += time.monotonic() - before
                record.update(status="submitted", submitted=True)
                charge = reservation  # Ambiguous failures retain an explicit upper reserve.
                save(path, record)
                req = urllib.request.Request(
                    "https://api.siliconflow.cn/v1/chat/completions",
                    data=json.dumps(payload).encode(),
                    headers={
                        "Authorization": "Bearer " + self.key,
                        "Content-Type": "application/json",
                    },
                )
                try:
                    with self.opener.open(req, timeout=timeout_seconds) as response:
                        data = json.load(response)
                    record["attempts"].append(dict(attempt=attempt + 1, http_status=200))
                    break
                except urllib.error.HTTPError as error:
                    record["attempts"].append(dict(attempt=attempt + 1, http_status=error.code))
                    self.limiters[model].finish(admission, 0, rate_limited=error.code == 429)
                    if error.code == 429:
                        charge = 0.0
                        if attempt < 4:
                            continue
                    # Error text may contain provider diagnostics, never auth headers.
                    detail = (
                        error.read(2000).decode(errors="replace").replace(self.key, "[REDACTED]")
                    )
                    raise TransportError(f"HTTP {error.code}: {detail}") from None
            usage = data.get("usage", {})
            actual_in, actual_out = usage.get("prompt_tokens"), usage.get("completion_tokens")
            if type(actual_in) is not int or type(actual_out) is not int:
                raise TransportError("missing_authoritative_usage")
            charge = (actual_in * config["prices"][0] + actual_out * config["prices"][1]) / 1e6
            self.limiters[model].finish(admission, actual_in + actual_out)
            choice = data["choices"][0]
            message = choice["message"]
            content = message.get("content") or ""
            reasoning = message.get("reasoning_content") or ""
            record.update(
                status="completed",
                usage=usage,
                input_tokens=actual_in,
                output_tokens=actual_out,
                total_tokens=actual_in + actual_out,
                cost_cny=charge,
                token_accounting_complete=True,
                response=content,
                reasoning_content=reasoning,
                response_model=data.get("model"),
                finish_reason=choice.get("finish_reason"),
                truncated=choice.get("finish_reason") != "stop",
                reasoning_tokens_reported=usage.get("completion_tokens_details", {}).get(
                    "reasoning_tokens"
                ),
                reasoning_tokens_local_estimate=len(self.tokenizers[model].encode(reasoning).ids)
                if reasoning
                else 0,
            )
            if actual_in > incoming or spent + actual_in + actual_out > cap:
                raise BudgetStop("provider_usage_exceeded_token_reservation")
            if thinking and not reasoning:
                raise TransportError("thinking_requested_but_no_reasoning_returned")
            return record
        except BudgetStop:
            record["status"] = "budget_stop"
            raise
        except Exception as error:
            record.update(
                status="incomplete_error",
                error=(type(error).__name__ + ": " + str(error)).replace(self.key, "[REDACTED]"),
            )
            raise TransportError(record["error"]) from None
        finally:
            record.update(seconds=time.monotonic() - started, quota_wait_seconds=waiting)
            if record.get("submitted") and not record["token_accounting_complete"]:
                record["unknown_usage_reserved_cny"] = charge
            save(path, record)
            self.meter.finish(reservation, charge)
