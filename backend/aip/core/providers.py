"""Registry of free model providers.

This file encodes the economic core of the platform. Every entry below is a
provider with a genuine free tier (or fully local inference), reachable over an
OpenAI-compatible HTTP interface. The router in `aip.core.llm` treats this as a
capability market: it asks for a capability, this registry answers with the
candidate models ranked by quality, and the router walks the list until one
answers.

Adding a provider is a data change, not a code change. Removing your API keys
degrades quality but never breaks the platform - Ollama and the analytical
engines keep working.

Rate limits are the *documented free tier* figures and are used for local
throttling so we stay inside the free allowance rather than discovering it via
HTTP 429. They are deliberately conservative.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from aip.core.config import Settings


class Capability(str, Enum):
    """What a model is being asked to do."""

    FAST = "fast"              # short, cheap, high-throughput turns
    REASONING = "reasoning"    # critique, arbitration, multi-constraint analysis
    LONG_CONTEXT = "long"      # whole-corpus / whole-document reasoning
    VISION = "vision"          # image understanding (room photos, plan scans)
    STRUCTURED = "structured"  # reliable JSON emission


class AuthStyle(str, Enum):
    BEARER = "bearer"
    HEADER_KEY = "header_key"
    QUERY_KEY = "query_key"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """A single addressable model."""

    id: str
    provider: str
    capabilities: frozenset[Capability]
    context_window: int
    quality: float               # 0-1 routing preference within a capability
    rpm: int                     # requests / minute on the free tier
    rpd: int                     # requests / day on the free tier
    supports_json: bool = True
    supports_tools: bool = False
    #: Measured round-trip for a short completion, from `verify_providers.py`.
    #: Routing on quality alone put every one of thirteen critics behind a
    #: 53-second model and pushed a full design run to five minutes, so latency
    #: is a first-class routing input rather than a footnote.
    typical_latency_ms: int = 3000
    notes: str = ""

    def handles(self, capability: Capability) -> bool:
        return capability in self.capabilities

    def routing_score(self, latency_sensitive: bool = True) -> float:
        """Quality, discounted by how long the model actually takes.

        A committee fans many critics across several candidates, so a model that
        is 4% better and 40x slower is not a better choice - it is the
        difference between an interactive tool and a batch job. Final
        arbitration and the client-facing rationale are single calls where
        quality should win outright, and those pass `latency_sensitive=False`.
        """
        if not latency_sensitive:
            return self.quality
        return self.quality / (1.0 + self.typical_latency_ms / 6000.0)


_ROTATION: dict[str, int] = {}


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """An OpenAI-compatible endpoint plus its credential source."""

    name: str
    base_url: str
    settings_key: str            # attribute on Settings holding the credential
    auth: AuthStyle = AuthStyle.BEARER
    auth_header: str = "Authorization"
    signup_url: str = ""
    free_tier_note: str = ""
    extra_headers: dict[str, str] = field(default_factory=dict)
    models: tuple[ModelSpec, ...] = ()

    def credentials(self, settings: Settings) -> list[str]:
        """Every key configured for the provider: a comma-separated list spreads
        a committee's burst of calls across several free-tier quotas."""
        raw = str(getattr(settings, self.settings_key, "") or "")
        return [k.strip() for k in raw.split(",") if k.strip()]

    def credential(self, settings: Settings) -> str:
        keys = self.credentials(settings)
        if not keys:
            return ""
        _ROTATION[self.name] = (_ROTATION.get(self.name, -1) + 1) % len(keys)
        return keys[_ROTATION[self.name]]

    def is_available(self, settings: Settings) -> bool:
        # Order matters. Ollama needs no credential, so an `AuthStyle.NONE`
        # short-circuit placed first would return True and leave the
        # `ollama_enabled` switch as dead code - which it was, and the router
        # kept probing a daemon the operator had explicitly turned off.
        if self.name == "ollama":
            return bool(settings.ollama_enabled)
        if self.auth is AuthStyle.NONE:
            return True
        return bool(self.credential(settings))

    def headers(self, settings: Settings) -> dict[str, str]:
        out = {"Content-Type": "application/json", **self.extra_headers}
        key = self.credential(settings)
        if self.auth is AuthStyle.BEARER and key:
            out[self.auth_header] = f"Bearer {key}"
        elif self.auth is AuthStyle.HEADER_KEY and key:
            out[self.auth_header] = key
        return out

    def resolved_base_url(self, settings: Settings) -> str:
        if self.name == "ollama":
            return settings.ollama_base_url.rstrip("/") + "/v1"
        return self.base_url.rstrip("/")


_ALL = frozenset(Capability)
_TEXT = frozenset({Capability.FAST, Capability.REASONING, Capability.STRUCTURED})
_TEXT_LONG = _TEXT | {Capability.LONG_CONTEXT}
_TEXT_VISION = _TEXT | {Capability.VISION}


# ---------------------------------------------------------------------------
# Provider catalogue (updated late 2026)
# ---------------------------------------------------------------------------

GOOGLE = ProviderSpec(
    name="google",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai",
    settings_key="google_api_key",
    signup_url="https://aistudio.google.com/apikey",
    free_tier_note="Google AI Studio free tier. Best free multimodal vision + 1M context.",
    models=(
        ModelSpec(
            "gemini-3.8-flash", "google", _ALL, 1048576, 0.95, 10, 250,
            supports_tools=True, typical_latency_ms=1100,
            notes="Flagship Gemini 3.8 Flash multimodal and reasoning model on the free tier.",
        ),
        ModelSpec(
            "gemini-3.5-flash-lite", "google", _ALL, 1048576, 0.86, 15, 1000,
            supports_tools=True, typical_latency_ms=650,
            notes="Ultra-fast high-quota Flash-Lite workhorse for chat and structured parsing.",
        ),
        ModelSpec(
            "gemini-3.1-pro-preview", "google", _ALL, 1048576, 0.97, 5, 100,
            supports_tools=True, typical_latency_ms=4800,
            notes="Highest free-tier quality; preferred for final arbitration when latency_sensitive=False.",
        ),
        ModelSpec(
            "gemini-2.5-flash", "google", _ALL, 1048576, 0.89, 10, 250,
            supports_tools=True, typical_latency_ms=1400,
            notes="Legacy alias fallback (automatically routed by Google AI Studio).",
        ),
    ),
)

GROQ = ProviderSpec(
    name="groq",
    base_url="https://api.groq.com/openai/v1",
    settings_key="groq_api_key",
    signup_url="https://console.groq.com/keys",
    free_tier_note="Free tier, no card. Fastest LPU inference available at zero cost.",
    # The router retires any 404'd model at runtime rather than blaming the
    # provider, so a withdrawn id degrades only one entry.
    models=(
        ModelSpec(
            "openai/gpt-oss-120b", "groq", _TEXT_LONG, 131072, 0.91, 30, 1000,
            supports_tools=True, typical_latency_ms=640,
        ),
        ModelSpec(
            "qwen/qwen3.8-27b", "groq", _TEXT_VISION | {Capability.LONG_CONTEXT}, 131072, 0.88, 30, 1000,
            supports_tools=True, typical_latency_ms=280,
            notes="27B multimodal Qwen 3.8 with image inputs and fast LPU decoding.",
        ),
        ModelSpec(
            "meta-llama/llama-4-scout-17b-16e-instruct", "groq", _TEXT_VISION | {Capability.LONG_CONTEXT},
            131072, 0.84, 30, 1000, supports_tools=True, typical_latency_ms=340,
            notes="Llama 4 Scout MoE with native vision and fast tool/JSON output.",
        ),
        ModelSpec(
            "llama-3.3-70b-versatile", "groq", _TEXT_LONG, 131072, 0.82, 30, 1000,
            supports_tools=True, typical_latency_ms=420,
        ),
    ),
)

CEREBRAS = ProviderSpec(
    name="cerebras",
    base_url="https://api.cerebras.ai/v1",
    settings_key="cerebras_api_key",
    signup_url="https://cloud.cerebras.ai/",
    free_tier_note=(
        "Very high tokens/sec. NOTE: new accounts may return 402 'Payment required' "
        "unless free credits are active."
    ),
    models=(
        ModelSpec("gpt-oss-120b", "cerebras", _TEXT_LONG, 131072, 0.90, 30, 14400, typical_latency_ms=450),
        ModelSpec("zai-glm-4.7", "cerebras", _TEXT_LONG, 131072, 0.87, 30, 14400, typical_latency_ms=500),
        ModelSpec("gemma-4-31b", "cerebras", _TEXT_LONG, 131072, 0.82, 30, 14400, typical_latency_ms=400),
    ),
)

# OpenRouter rotates ':free' slugs regularly; `openrouter/free` serves as a
# resilient meta-router fallback so OpenRouter never runs out of a valid slug.
OPENROUTER = ProviderSpec(
    name="openrouter",
    base_url="https://openrouter.ai/api/v1",
    settings_key="openrouter_api_key",
    signup_url="https://openrouter.ai/keys",
    free_tier_note="Aggregator. Only ':free' model ids and 'openrouter/free' are used, so spend stays zero.",
    extra_headers={
        "HTTP-Referer": "https://github.com/aip-platform",
        "X-Title": "Architect Intelligence Platform",
    },
    models=(
        ModelSpec(
            "nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter", _TEXT_LONG, 1000000, 0.93, 20, 50,
            notes="550B MoE at 1M context, free. Strongest zero-cost text model available.",
            typical_latency_ms=38000,
        ),
        ModelSpec(
            "nvidia/nemotron-3-super-120b-a12b:free", "openrouter",
            frozenset({Capability.REASONING, Capability.LONG_CONTEXT, Capability.STRUCTURED}),
            262144, 0.88, 20, 50,
            notes="Reasons out loud before answering; the router strips the trace.",
            typical_latency_ms=6500,
        ),
        ModelSpec(
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", "openrouter", _ALL, 262144, 0.86, 20, 50,
            supports_tools=True, typical_latency_ms=4800,
            notes="30B hybrid MoE multimodal omni model with vision and reasoning.",
        ),
        ModelSpec(
            "google/gemma-4-31b-it:free", "openrouter", _TEXT_VISION | {Capability.LONG_CONTEXT},
            262144, 0.84, 20, 50, typical_latency_ms=7000,
        ),
        ModelSpec(
            "qwen/qwen3.8-27b:free", "openrouter", _TEXT_VISION | {Capability.LONG_CONTEXT},
            262144, 0.83, 20, 50, typical_latency_ms=6000,
        ),
        ModelSpec(
            "google/gemma-4-26b-a4b-it:free", "openrouter", _TEXT_VISION | {Capability.LONG_CONTEXT},
            262144, 0.81, 20, 50, typical_latency_ms=5200,
        ),
        ModelSpec(
            "openrouter/free", "openrouter", _ALL, 131072, 0.72, 20, 50,
            typical_latency_ms=5500,
            notes="OpenRouter meta-router: automatically picks an available free model matching capabilities.",
        ),
    ),
)

NVIDIA = ProviderSpec(
    name="nvidia",
    base_url="https://integrate.api.nvidia.com/v1",
    settings_key="nvidia_api_key",
    signup_url="https://build.nvidia.com/",
    free_tier_note="Rate-limited free hosted NIM endpoints for prototyping and development (no card).",
    models=(
        ModelSpec(
            "nvidia/nemotron-3-ultra-550b-a55b", "nvidia", _TEXT_LONG, 1000000, 0.93, 40, 1000,
            supports_tools=True, typical_latency_ms=4500,
        ),
        ModelSpec(
            "deepseek-ai/deepseek-v4.1-flash", "nvidia", _ALL, 131072, 0.90, 40, 1000,
            supports_tools=True, typical_latency_ms=1600,
            notes="DeepSeek V4.1 Flash multimodal MoE.",
        ),
        ModelSpec(
            "nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia", _TEXT_LONG, 262144, 0.87, 40, 1000,
            supports_tools=True, typical_latency_ms=900,
        ),
        ModelSpec(
            "meta/llama-4-scout-17b-16e-instruct", "nvidia", _TEXT_VISION | {Capability.LONG_CONTEXT},
            131072, 0.84, 40, 1000, typical_latency_ms=1200,
        ),
    ),
)

MISTRAL = ProviderSpec(
    name="mistral",
    base_url="https://api.mistral.ai/v1",
    settings_key="mistral_api_key",
    signup_url="https://console.mistral.ai/api-keys",
    free_tier_note="Free experimental tier on Mistral Studio.",
    models=(
        ModelSpec(
            "mistral-large-latest", "mistral", _ALL, 1000000, 0.90, 20, 500,
            supports_tools=True, typical_latency_ms=2600,
            notes="Mistral Large 4 evergreen alias with native multimodal vision.",
        ),
        ModelSpec(
            "mistral-medium-latest", "mistral", _ALL, 262144, 0.84, 20, 500,
            supports_tools=True, typical_latency_ms=1800,
        ),
        ModelSpec(
            "mistral-small-latest", "mistral", _ALL, 262144, 0.81, 30, 500,
            supports_tools=True, typical_latency_ms=1100,
            notes="Mistral Small 4 evergreen alias with native vision.",
        ),
    ),
)

TOGETHER = ProviderSpec(
    name="together",
    base_url="https://api.together.xyz/v1",
    settings_key="together_api_key",
    signup_url="https://api.together.ai/settings/api-keys",
    free_tier_note="Free endpoints available for selected open models.",
    models=(
        ModelSpec(
            "meta-llama/Llama-4-Scout-17B-16E-Instruct", "together",
            _TEXT_VISION | {Capability.LONG_CONTEXT}, 131072, 0.84, 12, 500,
        ),
        ModelSpec(
            "meta-llama/Llama-3.3-70B-Instruct-Turbo-Free", "together", _TEXT_LONG, 131072, 0.83, 12, 500,
        ),
        ModelSpec(
            "deepseek-ai/DeepSeek-R1-Distill-Llama-70B-free", "together",
            frozenset({Capability.REASONING}), 131072, 0.82, 12, 500,
        ),
    ),
)

HUGGINGFACE = ProviderSpec(
    name="huggingface",
    base_url="https://router.huggingface.co/v1",
    settings_key="huggingface_api_key",
    signup_url="https://huggingface.co/settings/tokens",
    free_tier_note="Monthly free inference credits via Hugging Face Inference Router.",
    models=(
        ModelSpec(
            "Qwen/Qwen3-VL-32B-Instruct", "huggingface", _TEXT_VISION | {Capability.LONG_CONTEXT},
            131072, 0.85, 10, 300,
        ),
        ModelSpec(
            "meta-llama/Llama-4-Scout-17B-16E-Instruct", "huggingface", _TEXT_VISION | {Capability.LONG_CONTEXT},
            131072, 0.83, 10, 300,
        ),
        ModelSpec(
            "meta-llama/Llama-3.3-70B-Instruct", "huggingface", _TEXT_LONG, 131072, 0.81, 10, 300,
        ),
    ),
)

OLLAMA = ProviderSpec(
    name="ollama",
    base_url="http://127.0.0.1:11434/v1",
    settings_key="ollama_base_url",
    auth=AuthStyle.NONE,
    signup_url="https://ollama.com/download",
    free_tier_note="Fully local. Unlimited, private, offline, permanently free.",
    models=(
        ModelSpec("qwen3.8:27b", "ollama", _ALL, 131072, 0.82, 600, 1_000_000, supports_tools=True, typical_latency_ms=3500),
        ModelSpec("gemma4:12b", "ollama", _ALL, 262144, 0.78, 600, 1_000_000, supports_tools=True, typical_latency_ms=2200),
        ModelSpec("qwen3.5:9b", "ollama", _TEXT_LONG, 131072, 0.74, 600, 1_000_000, supports_tools=True, typical_latency_ms=1600),
        ModelSpec("qwen3-vl:8b", "ollama", _TEXT_VISION | {Capability.LONG_CONTEXT}, 131072, 0.73, 600, 1_000_000, typical_latency_ms=2000),
        ModelSpec("gemma4:e4b", "ollama", _TEXT_VISION, 131072, 0.70, 600, 1_000_000, typical_latency_ms=1000),
        ModelSpec("qwen3:8b", "ollama", _TEXT_LONG, 40960, 0.68, 600, 1_000_000, typical_latency_ms=1500),
    ),
)


PROVIDERS: tuple[ProviderSpec, ...] = (
    GOOGLE,
    GROQ,
    CEREBRAS,
    OPENROUTER,
    NVIDIA,
    MISTRAL,
    TOGETHER,
    HUGGINGFACE,
    OLLAMA,
)

PROVIDERS_BY_NAME: dict[str, ProviderSpec] = {p.name: p for p in PROVIDERS}


def all_models() -> list[ModelSpec]:
    return [m for p in PROVIDERS for m in p.models]


def available_providers(settings: Settings) -> list[ProviderSpec]:
    return [p for p in PROVIDERS if p.is_available(settings)]


def candidates_for(
    capability: Capability,
    settings: Settings,
    *,
    min_context: int = 0,
    exclude_providers: frozenset[str] = frozenset(),
    latency_sensitive: bool = True,
) -> list[ModelSpec]:
    """Models that can serve `capability`, best first.

    Diversity matters for the multi-agent consensus: two critics running the same
    weights produce correlated errors, which defeats the point of an ensemble.
    The router therefore also uses this list to spread agents across *providers*,
    not just across model ids.
    """
    usable: list[ModelSpec] = []
    for provider in available_providers(settings):
        if provider.name in exclude_providers:
            continue
        for model in provider.models:
            if model.handles(capability) and model.context_window >= min_context:
                usable.append(model)
    usable.sort(key=lambda m: m.routing_score(latency_sensitive), reverse=True)
    return usable


def diversified(models: list[ModelSpec], count: int) -> list[ModelSpec]:
    """Pick `count` models maximising provider diversity, then quality.

    Round-robins across providers so an ensemble of N agents draws on as many
    independent model families as possible before it repeats one.
    """
    buckets: dict[str, list[ModelSpec]] = {}
    for model in models:
        buckets.setdefault(model.provider, []).append(model)
    for bucket in buckets.values():
        bucket.sort(key=lambda m: m.routing_score(), reverse=True)

    order = sorted(buckets, key=lambda name: buckets[name][0].routing_score(), reverse=True)
    picked: list[ModelSpec] = []
    depth = 0
    while len(picked) < count and order:
        progressed = False
        for name in order:
            bucket = buckets[name]
            if depth < len(bucket):
                picked.append(bucket[depth])
                progressed = True
                if len(picked) == count:
                    return picked
        if not progressed:
            break
        depth += 1
    return picked


def provider_setup_report(settings: Settings) -> list[dict[str, object]]:
    """Human-facing status of every provider - powers the onboarding screen."""
    rows: list[dict[str, object]] = []
    for provider in PROVIDERS:
        rows.append(
            {
                "provider": provider.name,
                "configured": provider.is_available(settings),
                "signup_url": provider.signup_url,
                "env_var": provider.settings_key.upper(),
                "free_tier": provider.free_tier_note,
                "models": len(provider.models),
                "best_quality": max((m.quality for m in provider.models), default=0.0),
                "capabilities": sorted(
                    {c.value for m in provider.models for c in m.capabilities}
                ),
            }
        )
    return rows
