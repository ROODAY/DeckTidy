# Anki Dupe Embedder

An Anki desktop add-on that finds duplicate cards Anki's own check misses: typos, different romanized spellings, reworded meanings and reversed cards. It can also split cards that hold several words and replace Tamil script with romanized Tamil.

It was built for a romanized Tamil and English deck. The local matching also works on other two-sided cards if you set `phonetics` to `none`, with some limits: it treats accented letters as different (`élève` and `eleve`), and it ignores spellings under three characters, which rules out many Chinese and Japanese words. The AI prompts and the Romanize tab are written for Tamil.

## What it does

**Tools > Find Duplicate Cards** opens a window with three tabs:

- **Duplicates** lists likely pairs. Merging keeps the card you choose, with its review history, and deletes the other. *Keep both* stops a pair being suggested again until one of the cards is edited.
- **Split** lists cards such as `paadu / aadu`. The first part keeps the original card's history and the rest become new cards.
- **Romanize** lists cards that contain Tamil script.

It also asks before you add a card you may already have. That check covers Anki's standard Add window. For cards added on a phone or in the experimental new editor, open the window and rescan.

Nothing changes until you press a button, and each change is one undo step.

## How matching works

1. **Locally, for free.** Spellings are reduced to a rough sound (`Thodarndhu` = `thodarnthu`), and meanings are compared by their words. About 1,400 cards take under a second.
2. **With a chat model, optionally.** *Check with AI* judges the pairs on screen. *AI sweep* sends the whole deck to look for missed ones.
3. **With an embedder, optionally.** This finds close meanings. It is off by default: on the deck this was built for, bge-m3 mostly added pairs that weren't duplicates, such as "It is cloudy" and "It was cloudy", and it couldn't read romanized Tamil.

AI features send card text to the provider you configure. With Ollama it stays on your computer.

## Install

Build the package and open it with Anki, then restart Anki:

```
python build.py
```

To use the AI features, select the add-on in **Tools > Add-ons**, click **Config**, and add an API key. [config.md](anki_dupe_embedder/config.md) describes every setting.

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
```

## License

[AGPL-3.0](LICENSE)
