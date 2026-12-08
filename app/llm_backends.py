"""LLM provider adapters. The agent talks to one small interface; the business rules never change.

Provider is chosen by MARICO_PROVIDER (claude | gemini), else by whichever API key is present.
- Claude  : Anthropic Messages API with tool use (needs ANTHROPIC_API_KEY, paid).
- Gemini  : Google Gemini API function calling (GEMINI_API_KEY, free tier available). Tries a chain of models
            and falls back to the next one when a model is overloaded (503) or out of free quota (429).
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field


def provider() -> str:
    p = os.environ.get("MARICO_PROVIDER", "").lower()
    if p in ("claude", "gemini"):
        return p
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    raise RuntimeError("NO_LLM_KEY")


@dataclass
class ToolUse:
    id: str
    name: str
    input: dict


@dataclass
class Step:
    texts: list[str] = field(default_factory=list)
    uses: list[ToolUse] = field(default_factory=list)
    refused: bool = False
    model: str = ""


# ------------------------------------------------------------------------------------------------
class ClaudeBackend:
    FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}

    def __init__(self, system_static: str, system_call: str, tools: list[dict], client=None):
        import anthropic
        self.client = client or anthropic.Anthropic()
        self.model = os.environ.get("MARICO_MODEL", "claude-opus-5-5")
        self.effort = os.environ.get("MARICO_EFFORT", "low")
        self.system = [{"type": "text", "text": system_static, "cache_control": {"type": "ephemeral"}},
                       {"type": "text", "text": system_call}]
        self.tools = tools
        self.messages: list = []

    # Saved between turns (serverless hosting): the API client is recreated instead of stored.
    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if k != "client"}

    def __setstate__(self, state):
        import anthropic
        self.__dict__.update(state)
        self.client = anthropic.Anthropic()

    def add_user_text(self, text: str):
        self.messages.append({"role": "user", "content": text})

    def add_tool_results(self, results: list[tuple[ToolUse, dict]]):
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(out, ensure_ascii=False, default=str),
             **({"is_error": True} if isinstance(out, dict) and out.get("ok") is False else {})} for u, out in results]})

    def step(self) -> Step:
        kw = dict(model=self.model, max_tokens=16000, system=self.system, tools=self.tools, messages=self.messages,
                  output_config={"effort": self.effort})
        if self.model in self.FALLBACK_MODELS:  # server-side refusal fallback
            resp = self.client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        else:
            resp = self.client.beta.messages.create(**kw)
        if resp.stop_reason == "refusal":
            return Step(refused=True, model=self.model)
        self.messages.append({"role": "assistant", "content": resp.content})
        return Step(texts=[b.text for b in resp.content if b.type == "text" and b.text.strip()],
                    uses=[ToolUse(b.id, b.name, b.input) for b in resp.content if b.type == "tool_use"]
                    if resp.stop_reason == "tool_use" else [], model=self.model)


# ------------------------------------------------------------------------------------------------
GEMINI_CHAIN = [m.strip() for m in os.environ.get(
    "MARICO_GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.5-flash,gemini-3.8-flash,gemini-4-hydrogen").split(",") if m.strip()]
# Live calls: if the model hasn't answered after HEDGE_S seconds, send the same request to the next model too and use
# whichever answers first. Google occasionally holds a request for 15-30 s; hedging turns those into ~5 s replies.
HEDGE_S = float(os.environ.get("MARICO_HEDGE_S", "4"))
_gemini_preferred: dict[str, tuple] = {}   # remembers the last (key, model) that worked, so later calls go there first


def _gemini_keys() -> list[str]:
    """GEMINI_API_KEY plus optional GEMINI_API_KEY_2 .. _5. Each key from a different Google project has its own
    free quota, so when one runs out the next one takes over."""
    names = ["GEMINI_API_KEY"] + [f"GEMINI_API_KEY_{i}" for i in range(2, 6)]
    return [os.environ[n] for n in names if os.environ.get(n)]


_gemini_clients: dict[str, object] = {}


def _gemini_client(api_key: str | None = None):
    from google import genai
    from google.genai import types
    api_key = api_key or _gemini_keys()[0]
    if api_key not in _gemini_clients:
        # No silent SDK retries: if a model is busy we move to the next model immediately (voice needs low latency)
        _gemini_clients[api_key] = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=1), timeout=25000))
    return _gemini_clients[api_key]


_SKIP = (429, 500, 503, 504, 404)
_pool = None


def gemini_generate(contents, config, chain: list[str], key: str = "agent"):
    """Try every (API key, model) pair, starting with the last one that worked; skip busy / out-of-quota ones.
    Live calls are hedged (see HEDGE_S); the scenario simulator just goes one by one."""
    pairs = [(k, m) for k in _gemini_keys() for m in chain]
    start = _gemini_preferred.get(key)
    order = ([start] if start in pairs else []) + [p for p in pairs if p != start]
    if key == "agent" and HEDGE_S > 0:
        return _hedged(contents, config, order, key)
    return _sequential(contents, config, order, key)


_NO_MINIMAL: set[str] = set()      # models that reject thinking_level=minimal; they get "low" instead


def _call(k, m, contents, config):
    from google.genai import errors, types
    if m in _NO_MINIMAL and config is not None and config.thinking_config is not None:
        config = config.model_copy(update={"thinking_config": types.ThinkingConfig(thinking_level="low")})
    try:
        return _gemini_client(k).models.generate_content(model=m, contents=contents, config=config), m
    except errors.ClientError as e:
        if getattr(e, "code", None) == 400 and "Thinking level" in str(e) and m not in _NO_MINIMAL:
            _NO_MINIMAL.add(m)
            return _call(k, m, contents, config)
        raise


def _skippable(e) -> bool:
    from google.genai import errors
    if isinstance(e, (errors.ServerError, errors.ClientError)):
        return getattr(e, "code", None) in _SKIP
    return isinstance(e, (TimeoutError, ConnectionError)) or type(e).__name__ in ("ReadTimeout", "ConnectTimeout", "RemoteProtocolError")


def _sequential(contents, config, order, key):
    last = None
    t0 = time.time()
    budget = 150 if key == "sim" else 55
    for attempt in range(2):                       # second pass after a short wait (free-tier per-minute limits)
        for k, m in order:
            if last is not None and time.time() - t0 > budget:
                raise last
            try:
                r = _call(k, m, contents, config)
                _gemini_preferred[key] = (k, m)
                return r
            except Exception as e:
                if _skippable(e):
                    last = e
                    continue
                raise
        time.sleep(15 if key == "sim" else 3)
    raise last


def _hedged(contents, config, order, key, budget: float = 55.0):
    global _pool
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="gemini")
    queue = list(order) + list(order)             # a second round, in case every model was briefly busy
    running: dict = {}
    last = None
    t0 = time.time()

    def launch():
        if queue:
            k, m = queue.pop(0)
            running[_pool.submit(_call, k, m, contents, config)] = (k, m)

    launch()
    while running:
        left = budget - (time.time() - t0)
        if left <= 0:
            break
        done, _ = wait(list(running), timeout=min(HEDGE_S, left), return_when=FIRST_COMPLETED)
        if not done:                              # slow answer: race a backup model (at most 3 in flight)
            if len(running) < 3:
                launch()
            continue
        for f in done:
            pair = running.pop(f)
            try:
                r = f.result()
            except Exception as e:
                if not _skippable(e):
                    raise
                last = e
                if not running:
                    launch()
                continue
            _gemini_preferred[key] = pair
            return r
    if last is not None:
        raise last
    raise TimeoutError("AI did not answer in time")


class GeminiBackend:
    def __init__(self, system_static: str, system_call: str, tools: list[dict]):
        from google.genai import types
        self.types = types
        decls = [types.FunctionDeclaration(name=t["name"], description=t["description"],
                                           parameters_json_schema={k: v for k, v in t["input_schema"].items() if k != "additionalProperties"})
                 for t in tools]
        self.config = types.GenerateContentConfig(
            system_instruction=system_static + "\n\n" + system_call,
            tools=[types.Tool(function_declarations=decls)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            # minimal thinking: replies in ~1-2 s instead of 4-9 s; the rules are enforced by the tools anyway
            thinking_config=types.ThinkingConfig(thinking_level=os.environ.get("MARICO_GEMINI_THINKING", "minimal")),
        )
        self.history: list = []
        self.model = ""

    # Saved between turns (serverless hosting): the history and config are plain data; the module reference is not.
    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if k != "types"}

    def __setstate__(self, state):
        from google.genai import types
        self.__dict__.update(state)
        self.types = types

    def add_user_text(self, text: str):
        self.history.append(self.types.Content(role="user", parts=[self.types.Part(text=text)]))

    def add_tool_results(self, results: list[tuple[ToolUse, dict]]):
        self.history.append(self.types.Content(role="user", parts=[
            self.types.Part.from_function_response(name=u.name, response={"result": out}, id=u.id or None) for u, out in results]))

    def step(self) -> Step:
        r, self.model = gemini_generate(self.history, self.config, GEMINI_CHAIN)
        cand = r.candidates[0] if r.candidates else None
        if cand is None or cand.content is None:
            return Step(refused=True, model=self.model)
        self.history.append(cand.content)                  # keep thought signatures intact
        parts = cand.content.parts or []
        texts = [p.text for p in parts if p.text and not p.thought and p.text.strip()]
        uses = [ToolUse(p.function_call.id or f"fc{i}", p.function_call.name, dict(p.function_call.args or {}))
                for i, p in enumerate(parts) if p.function_call]
        return Step(texts=texts, uses=uses, model=self.model)


def make_backend(system_static: str, system_call: str, tools: list[dict], client=None):
    if client is not None:            # injected (tests / fake clients) -> Claude-shaped
        return ClaudeBackend(system_static, system_call, tools, client=client)
    return ClaudeBackend(system_static, system_call, tools) if provider() == "claude" else GeminiBackend(system_static, system_call, tools)


# ------------------------------------------------------------------------------------------------
def simple_chat(system: str, messages: list[dict]) -> str:
    """Plain text chat (used by the retailer simulator). messages: [{'role': 'user'|'assistant', 'content': str}]"""
    if provider() == "claude":
        import anthropic
        r = anthropic.Anthropic().messages.create(model="claude-sonnet-5-5", max_tokens=1000, system=system,
                                                  messages=messages, output_config={"effort": "low"})
        return "".join(b.text for b in r.content if b.type == "text").strip()
    from google.genai import types
    contents = [types.Content(role="user" if m["role"] == "user" else "model", parts=[types.Part(text=m["content"])]) for m in messages]
    cfg = types.GenerateContentConfig(system_instruction=system, thinking_config=types.ThinkingConfig(thinking_level="low"))
    chain = [m.strip() for m in os.environ.get("MARICO_SIM_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.5-flash").split(",")]
    r, _ = gemini_generate(contents, cfg, chain, key="sim")
    return (r.text or "").strip()
