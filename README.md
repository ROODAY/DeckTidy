# Deck Tidy

An Anki desktop add-on that finds duplicate cards Anki's own check misses: typos, different romanized spellings, reworded meanings and reversed cards. It can also split cards that hold several words, fix formatting, proofread, and replace Tamil script with romanized Tamil.

It was built for a romanized Tamil and English deck. The local matching also works on other two-sided cards if you set the language to Other, with some limits: it treats accented letters as different (`élève` and `eleve`), and it ignores the spelling of single-character words, which affects Chinese and Japanese. To support another language properly, add a profile to [languages.py](anki_dupe_embedder/languages.py).

## What it does

**Tools > Deck Tidy** opens a window with four tabs:

- **Duplicates** lists likely pairs. Merging keeps the card you choose, with its review history, and deletes the other. *Keep both* stops a pair being suggested again until one of the cards is edited.
- **Split** lists cards such as `paadu / aadu`. The first part keeps the original card's history and the rest become new cards. Lists of example words become one card per word, leaving out words that already have a card. Words that share a meaning can stay together.
- **Clean up** fixes spacing, capitals, labels and leftover HTML from pasted text without AI, in bulk. *Proofread with AI* suggests spelling and grammar fixes card by card, adds labels to Tamil words (`[Noun]`, `[Adj.]`, `[Weak verb]`, `[-ndh for past]`), and asks when a translation looks wrong. Label changes can be saved in bulk. You can add your own rules in the settings.
- **Romanize** lists cards that contain Tamil script.

It also asks before you add a card you may already have. That check covers Anki's standard Add window. For cards added on a phone or in the experimental new editor, open the window and rescan.

Nothing changes until you press a button, and each change is one undo step.

## How matching works

1. **Locally, for free.** Spellings are reduced to a rough sound (`Thodarndhu` = `thodarnthu`), and meanings are compared by their words. About 2,200 cards take under a second.
2. **With a chat model, optionally.** *Check with AI* judges the pairs on screen. *AI sweep* sends the whole deck to look for missed ones.
3. **With an embedder, optionally.** This finds close meanings. It is off by default: on the deck this was built for, bge-m3 mostly added pairs that weren't duplicates, such as "It is cloudy" and "It was cloudy", and it couldn't read romanized Tamil.

AI features send card text to the provider you configure. With Ollama it stays on your computer.

## Install

In Anki, open **Tools > Add-ons > Get Add-ons**, enter the code `1682624691`, then restart Anki. Anki offers updates when they are published on [AnkiWeb](https://ankiweb.net/shared/info/1682624691).

You can also download [deck_tidy.ankiaddon](https://github.com/ROODAY/DeckTidy/releases/latest/download/deck_tidy.ankiaddon) and open it with Anki. Both ways install to the same place, and updating keeps your settings and saved answers.

To use the AI features, open **Tools > Deck Tidy**, click **Settings**, and add an API key. [config.md](anki_dupe_embedder/config.md) describes every setting.

Versions before 0.3.2 were installed in a folder called `anki_dupe_embedder`. Installing a newer one turns the old copy off. To keep its settings and saved answers, close Anki and rename that folder to `1682624691` before you update.

| Provider | Chat | Embeddings |
|---|---|---|
| Anthropic | Yes | No, Anthropic has no embedding model |
| OpenAI | Yes | Yes |
| DeepSeek | Yes | Not set up |
| Voyage AI | No | Yes |
| Ollama | Yes | Yes |
| Other OpenAI-style servers | Yes | Yes |

Tested on Anki 26.11.

## Development

```
pip install aqt==26.11 pytest ruff
pytest
ruff check .
python build.py
```

The last command writes `dist/deck_tidy.ankiaddon`. To release a version, change `human_version` in `manifest.json`, then push a matching tag such as `v0.3.2`. GitHub Actions runs the tests, builds the add-on and publishes the release. Then upload the same file to AnkiWeb by hand.

## License

[AGPL-3.0](LICENSE)
