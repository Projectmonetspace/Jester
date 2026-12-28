# Setup and distribution checkpoint

84d8514 adds an offline destination summary on Models. It covers configured screen roles, speech recognition, spoken replies, research overrides and the task spending limit. It displays no URLs, tokens or names of private servers. The summary classifies the configured first hop, including fallbacks. It does not test credentials or guarantee that a server never forwards data.

A local planner preset can leave speech routed to a hosted model. Review the speech chain separately. For hosted use, configure the provider and a spending cap. For an OpenAI-compatible server, use Providers → Your own provider. A loopback address means the first hop is on this computer. Confirm installed model capacity before enabling large models. No automatic model installation or subscription authentication was added.

57 tests passed across slots and desktop setup, then 31 slot tests passed after adding malformed reference handling. Existing tests cover offline cached models, saved keys, small windows, and no paid completions during browsing. No measured startup gain is claimed. Verification of optional model downloads, new package installation, upgrade, signing, rollback and removal remains open. See [platform assignment](CLAUDE-CODE.md). Revert 84d8514 to remove this display.
