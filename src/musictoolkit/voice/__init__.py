"""The DJ's voice: what is said before a song (a sentence made of facts the DJ counted), what a small model may and may not change in it, and the sound that is made of it.

Nothing here is on unless `[voice] speak_command` in config.toml says how to make a sound from text. A model is only ever asked to put the facts into a sentence, and what it answers is checked
against the facts: if it adds a number or a name that was not in them, or does not answer in time, the sentence the DJ made itself is said instead (see `words.py`).
"""
