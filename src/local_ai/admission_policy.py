"""Runtime admission settings shared by the agent and the evaluator."""
import os
from dataclasses import dataclass, field

DEFAULT_CASES = {
    "native": (10, 100), "selection": (10, 90), "parameters": (10, 90),
    "results": (10, 90), "unnecessary": (10, 100), "multistep": (10, 80),
    "recovery": (5, 80), "streaming": (3, 100),
}
BENCHMARK_VERSION = "1"
TOOL_PROTOCOL_VERSION = "1"
OUTPUT_BUDGET = 1700


@dataclass(frozen=True)
class AdmissionPolicy:
    context: int = 16384
    rules: dict[str, tuple[int, int]] = field(default_factory=lambda: DEFAULT_CASES.copy())
    ttl_hours: int = 168
    retry_seconds: int = 300
    call_timeout: int = 100

    @classmethod
    def environment(cls) -> "AdmissionPolicy":
        import json

        context = int(os.getenv("LOCAL_AI_MIN_CONTEXT", "16384"))
        rules = DEFAULT_CASES.copy()
        overrides = json.loads(os.getenv("LOCAL_AI_BENCHMARK_RULES", "{}"))
        if not 2048 <= context <= 131072 or not isinstance(overrides, dict):
            raise ValueError("Invalid model admission settings")
        for key, values in overrides.items():
            if (key not in rules or not isinstance(values, list) or len(values) != 2
                    or any(type(value) is not int for value in values)
                    or not 1 <= values[0] <= 200 or not 1 <= values[1] <= 100):
                raise ValueError(f"Invalid model benchmark rule: {key}")
            rules[key] = tuple(values)
        return cls(context=context, rules=rules)
