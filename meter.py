import math
from dataclasses import dataclass
from typing import Literal

MODEL_CONTEXT_WINDOWS = {
    # Claude
    "claude-opus-4-7": 200_000,
    "claude-sonnet-4-6": 200_000,
    "claude-haiku-4-5-20251001": 200_000,
    "claude-haiku-4-5": 200_000,
    # Groq / Llama
    "llama-3.3-70b-versatile": 128_000,
    "llama-3.1-70b-versatile": 128_000,
    "llama-3.1-8b-instant": 131_072,
    "llama3-70b-8192": 8_192,
    "llama3-8b-8192": 8_192,
    # Groq / other
    "mixtral-8x7b-32768": 32_768,
    "gemma2-9b-it": 8_192,
    "gemma-7b-it": 8_192,
}
DEFAULT_CONTEXT_WINDOW = 128_000
RESPONSE_RESERVE = 4_096
LARGE_CONTEXT_WINDOW = 1_000_000

# Logistic heuristic: plateau to about 40%, sharp past 70%. It measures how full
# the window is. It is NOT a validated measure of answer quality.
_SCORE_K = 14       # steepness
_SCORE_C = 0.78     # inflection point (78% pressure)
_SCORE_LO = 1 / (1 + math.exp(_SCORE_K * (1.0 - _SCORE_C)))
_SCORE_HI = 1 / (1 + math.exp(_SCORE_K * (0.0 - _SCORE_C)))


def assumed_window(model: str | None, live_tokens: int = 0) -> int:
    """Best guess when Claude Code has not told us the real window size."""
    is_claude = (model or "").startswith("claude")
    window = MODEL_CONTEXT_WINDOWS.get(model, 200_000 if is_claude else DEFAULT_CONTEXT_WINDOW)
    # Holding more tokens than the window is impossible, so it must be the large variant.
    return LARGE_CONTEXT_WINDOW if is_claude and live_tokens > window else window


@dataclass
class SessionStats:
    model: str
    turns: int = 0
    # Cumulative: use for spend tracking
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    # Tokens in the window right now: input + cache + output of the last response
    live_context_tokens: int = 0
    window: int | None = None  # exact size when known, else looked up by model

    def update_live_context(self, new_tokens: int) -> None:
        self.live_context_tokens = new_tokens

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.total_output_tokens

    @property
    def context_window(self) -> int:
        return self.window or assumed_window(self.model, self.live_context_tokens)

    @property
    def usable_window(self) -> int:
        return self.context_window - RESPONSE_RESERVE

    @property
    def context_pressure(self) -> float:
        """Share of the usable window in use. Not smoothed: an average lags, so it
        reads low while context grows and stays high after a compaction."""
        return min(1.0, self.live_context_tokens / self.usable_window)

    @property
    def context_pressure_score(self) -> float:
        """0-100. Logistic: plateau until ~40% pressure, cliff at 90%+."""
        raw = 1 / (1 + math.exp(_SCORE_K * (self.context_pressure - _SCORE_C)))
        return max(0.0, round(100 * (raw - _SCORE_LO) / (_SCORE_HI - _SCORE_LO), 1))

    @property
    def status(self) -> Literal["fresh", "warm", "strained", "critical"]:
        s = self.context_pressure_score
        if s >= 70:
            return "fresh"
        elif s >= 40:
            return "warm"
        elif s >= 15:
            return "strained"
        return "critical"

    @property
    def status_color(self) -> str:
        return {
            "fresh": "green",
            "warm": "yellow",
            "strained": "orange3",
            "critical": "red",
        }[self.status]
