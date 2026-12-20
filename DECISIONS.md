# Decision: repair context-iq with ground truth token tracking

1. **Broken in public:** a fresh install following the README crashed on start (`mcp>=1.0.0` now resolves to 2.x), and the repository had zero tests.
2. **Wrong premise:** it asked the model to report its own token counts, which a model cannot observe, so every score rested on guesses.
3. **Why not the others:** Incident Atlas Pro and LLM Council already have tests and evaluation harnesses, and a retrieval benchmark with real embedding models was blocked here (Hugging Face unreachable).
4. **Why it can be proven for $0:** the real Claude Code binary can be driven by a local stub model, so every token count has a known correct answer.
5. **Profile value:** it shows MCP (Model Context Protocol) server work, evaluation against ground truth, and contract testing of a third party tool, which map to AI integration and AI Software Development Engineer roles.
