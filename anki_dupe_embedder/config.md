These are the values behind Deck Tidy's **Settings** window, which is the easier way to change them.

**chat**: the AI used by "Check with AI", "AI sweep" and "Suggest with AI".

- `provider`: `anthropic`, `openai`, `deepseek`, `ollama` or `custom` (any server with an OpenAI-style `/chat/completions`).
- `api_key`: stored as plain text in this add-on's folder and not synced. Or leave it empty and set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `DEEPSEEK_API_KEY` in your environment.
- `model`: empty means `claude-opus-5-6` for Anthropic. Required for the others.
- `base_url`: empty means the provider's usual address. Required for `custom`.
- `effort`: Anthropic only. `low`, `medium` or `high`; empty to leave it out for models that don't support it.

**embeddings**: optional search for cards with close meanings. Off while `provider` is empty.

- `provider`: `openai`, `voyage`, `ollama` or `custom` (any server with an OpenAI-style `/embeddings`).
- `model`: empty means `text-embedding-3-large`, `voyage-4-large` or `bge-m3`.
- `threshold`: how close two meanings must be, from 0 to 1. The right value depends on the model.

**front_field**, **back_field**: field names to compare. Empty means the first two fields.

**language**: `tamil` treats common romanized Tamil spellings as equal (th/dh/d, zh/l, aa/a), tells the AI about them, and shows the Romanize tab. `other` compares letters as written and lets the AI work out the language.

**warn_when_adding**: ask before adding a card you may already have.

**proofreading_rules**: your own instructions for *Proofread with AI*, as a list of sentences. For example: `["Write numbers as digits on the English side."]`. With `language` set to `tamil`, the AI already adds labels such as `[Noun]`, `[Adj.]`, `[Weak verb]` and `[-ndh for past]`; a rule here can override that. Changing the rules makes every card eligible for proofreading again.
