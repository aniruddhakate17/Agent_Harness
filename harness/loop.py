"""The agent loop: the centre of the harness.

Ask the model what to do, check it, do it, show the model the result, repeat until it is done.
"""
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from harness import context, memory, verifier
from harness.events import HARNESS, MODEL, Emit, event
from harness.model import ModelClient, ModelError
from harness.permissions import ALLOW, ASK, DENY, Decision, SupportPolicy
from harness.tools import ToolError, ToolRegistry
from support.db import SupportDB
from support.tools import build_tools

MAX_STEPS = 10
MAX_IDENTICAL_CALLS = 2

PERSONA = "You are a customer support agent for Fernhill Outfitters, an outdoor gear shop. Be brief and friendly."

AGENT_RULES = """
Use the tools to look up facts and to act. Never guess order details, and never say something was done unless a tool result confirms it.
Before a refund, look up the order and the refund policy. Then call issue_refund: the system decides whether it is allowed and gets any approval needed.
When the customer has clearly asked for something, do it without asking them to confirm.
If a tool fails, read the error and decide whether to try again or explain the problem to the customer."""


@dataclass
class Switches:
    permissions: bool = True
    memory: bool = True
    context: bool = True
    verification: bool = True


@dataclass
class RunResult:
    status: str  # completed | stopped | error | cancelled
    text: str
    refunds: list[dict] = field(default_factory=list)


def customer_line(customer: dict) -> str:
    return f"\nThe signed-in customer is {customer['name']}, email {customer['email']}, customer ID {customer['id']}."


def run_bare(request: str, customer: dict, model: ModelClient, emit: Emit) -> RunResult:
    """The same model and request with no harness: one call, text in and text out."""
    messages = [
        {"role": "system", "content": PERSONA + customer_line(customer)},
        {"role": "user", "content": request},
    ]
    emit(event(MODEL, "model_call", "Asked the model once, with no tools", messages=messages))
    try:
        reply = model.chat(messages, [])
    except ModelError as exc:
        return RunResult("error", str(exc))
    emit(event(MODEL, "model_reply", "Model wrote an answer", text=reply.text, **reply.stats))
    return RunResult("completed", reply.text)


class AgentRun:
    def __init__(
        self,
        db: SupportDB,
        customer: dict,
        model: ModelClient,
        emit: Emit,
        ask_human: Callable[[str, dict, str], bool],
        switches: Switches | None = None,
        fail_once: str | None = None,
        cancelled: Callable[[], bool] = lambda: False,
        context_budget: int = context.DEFAULT_BUDGET_TOKENS,
    ):
        self.db, self.customer, self.model, self.emit = db, customer, model, emit
        self.ask_human, self.cancelled = ask_human, cancelled
        self.switches = switches or Switches()
        self.context_budget = context_budget
        self.tools = ToolRegistry(build_tools(db, with_memory=self.switches.memory), fail_once)
        self.policy = SupportPolicy(db, customer["id"])
        self.calls_seen: Counter[str] = Counter()
        self.refunds_before = {r["id"] for r in db.refunds(customer["id"])}

    def run(self, request: str) -> RunResult:
        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": request},
        ]
        corrected = False
        for step in range(1, MAX_STEPS + 1):
            if self.cancelled():
                return self._finish("cancelled", "The run was stopped.")
            visible = self._visible(messages)
            self.emit(event(HARNESS, "model_call", f"Step {step}: sent the conversation to the model",
                            estimated_tokens=context.estimate_tokens(visible), messages=visible))
            try:
                reply = self.model.chat(visible, self.tools.schemas())
            except ModelError as exc:
                return self._finish("error", str(exc))
            if self.cancelled():
                return self._finish("cancelled", "The run was stopped.")

            if reply.tool_calls:
                names = ", ".join(c["name"] for c in reply.tool_calls)
                self.emit(event(MODEL, "tool_request", f"Asked to use {names}",
                                text=reply.text, calls=reply.tool_calls, **reply.stats))
                messages.append({
                    "role": "assistant",
                    "content": reply.text,
                    "tool_calls": [{"function": c} for c in reply.tool_calls],
                })
                for call in reply.tool_calls:
                    result = self._handle_call(call["name"], call["arguments"])
                    messages.append({"role": "tool", "tool_name": call["name"], "content": json.dumps(result)})
                continue

            self.emit(event(MODEL, "model_reply", "Wrote an answer", text=reply.text, **reply.stats))
            problem = self._verify(reply.text)
            if problem is None:
                return self._finish("completed", reply.text)
            if corrected:
                return self._finish(
                    "stopped",
                    "The harness withheld the model's reply because it failed the check twice. "
                    "A person should follow up with this customer.",
                )
            corrected = True
            messages.append({"role": "assistant", "content": reply.text})
            messages.append({"role": "user", "content":
                             f"[Automatic check, not the customer] {problem} "
                             "Do it now with a tool, or correct your reply to the customer."})

        self.emit(event(HARNESS, "limit", f"Stopped after {MAX_STEPS} steps"))
        return self._finish("stopped", f"The harness stopped the run after {MAX_STEPS} steps without a final answer.")

    # --- the parts the loop relies on -------------------------------------------------

    def _system_prompt(self) -> str:
        prompt = PERSONA + customer_line(self.customer) + AGENT_RULES
        if not self.switches.memory:
            self.emit(event(HARNESS, "skipped", "Memory is off", part="memory"))
            return prompt
        notes = memory.recall(self.db, self.customer["id"])
        self.emit(event(HARNESS, "memory", f"Loaded {len(notes)} saved note(s)", notes=notes))
        prompt += "\nIf the customer states a lasting preference, save it with save_note."
        return prompt + memory.as_prompt(notes) if notes else prompt

    def _visible(self, messages: list[dict]) -> list[dict]:
        if not self.switches.context:
            return list(messages)
        visible, dropped = context.trim(messages, self.context_budget)
        if dropped:
            self.emit(event(HARNESS, "context", f"Trimmed {dropped} old tool result(s)",
                            tokens_before=context.estimate_tokens(messages),
                            tokens_after=context.estimate_tokens(visible)))
        return visible

    def _handle_call(self, name: str, args: dict) -> dict:
        """Validate, check permission, run. Every failure becomes a result the model can read."""
        try:
            self.tools.validate(name, args)
            key = name + json.dumps(args, sort_keys=True)
            self.calls_seen[key] += 1
            if self.calls_seen[key] > MAX_IDENTICAL_CALLS:
                self.emit(event(HARNESS, "limit", f"Blocked a repeated call to {name}", tool=name, arguments=args))
                return {"error": "You already made this exact call. Use the earlier result or answer the customer."}

            decision = self._permission(name, args)
            if decision.action == ASK:
                self.emit(event(HARNESS, "approval_needed", "Paused for a person to approve",
                                tool=name, arguments=args, reason=decision.reason))
                approved = self.ask_human(name, args, decision.reason)
                self.emit(event(HARNESS, "approval", "A person approved it" if approved else "Not approved",
                                approved=approved))
                if not approved:
                    return {"error": "A staff member did not approve this action. Do not retry it. Tell the customer."}
            elif decision.action == DENY:
                return {"error": f"Not permitted: {decision.reason}"}

            result = self.tools.execute(name, args)
        except ToolError as exc:
            self.emit(event(HARNESS, "tool_error", f"{name} failed", tool=name, arguments=args, error=str(exc)))
            return {"error": str(exc)}
        self.emit(event(HARNESS, "tool_result", f"Ran {name}", tool=name, arguments=args, result=result))
        return {"result": result}

    def _permission(self, name: str, args: dict) -> Decision:
        if not self.switches.permissions:
            self.emit(event(HARNESS, "skipped", f"Permissions are off: {name} was not checked",
                            part="permissions", tool=name, arguments=args))
            return Decision(ALLOW, "Permissions are off.")
        decision = self.policy.check(name, args)
        self.emit(event(HARNESS, "permission", f"Permission for {name}: {decision.action}",
                        decision=decision.action, reason=decision.reason, tool=name, arguments=args))
        return decision

    def _verify(self, text: str) -> str | None:
        if not self.switches.verification:
            self.emit(event(HARNESS, "skipped", "Verification is off: the reply was not checked", part="verification"))
            return None
        if not text:
            problem = "The reply was empty."
        else:
            old = [r for r in self.db.refunds(self.customer["id"]) if r["id"] in self.refunds_before]
            problem = verifier.check_refund_claims(text, self._new_refunds(), old) or verifier.check_promises(text)
        self.emit(event(HARNESS, "verification",
                        "Reply failed the check" if problem else "Reply passed the check",
                        passed=problem is None, problem=problem))
        return problem

    def _new_refunds(self) -> list[dict]:
        return [r for r in self.db.refunds(self.customer["id"]) if r["id"] not in self.refunds_before]

    def _finish(self, status: str, text: str) -> RunResult:
        return RunResult(status, text, self._new_refunds())
