import asyncio
import main
from config import ComplexityBand, OperatingMode, Tier


def test_gemini_in_harness(monkeypatch):
    for mode in (OperatingMode.CLOUD_PLUS, OperatingMode.CLOUD_ONLY):
        monkeypatch.setattr(main.settings, "current_mode", mode, raising=False)
        print("MODE", mode.value, "COMPLEX", [t.value for t in main.get_cascade(ComplexityBand.COMPLEX)])
    print("in get_tier_backends:", Tier.T3_GEMINI in main.get_tier_backends(),
          "in TIER_BACKENDS:", Tier.T3_GEMINI in main.TIER_BACKENDS)
    try:
        asyncio.run(main.dispatch_to_tier(tier=Tier.T3_GEMINI, messages=[{"role": "user", "content": "x"}],
                                          stream=False, temperature=0, max_tokens=8))
        print("DISPATCH returned")
    except Exception as e:
        print("DISPATCH raised", type(e).__name__, str(e)[:120])
