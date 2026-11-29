"""What the DJ says before a song, and what a small model may and may not do to it: the sentence from the facts, and every reason for which an answer is thrown away."""

from __future__ import annotations

import pytest

from musictoolkit.voice.words import MAX_LENGTH, MIN_LENGTH, OPENINGS, PUNCTUATION, Facts, clean, problem, sentence, tidy

GLACIER = Facts.of("Glacier", "Aurora Vale", "Northern Lights", "You played it 41 times in 2023 and not since March 2024")


# ------------------------------------------------------------------------------------------------------------------------- the facts


def test_the_limits_of_what_may_be_said_are_the_numbers_the_guide_gives() -> None:
    assert (MIN_LENGTH, MAX_LENGTH) == (8, 240)


def test_an_address_in_capitals_is_an_address() -> None:
    assert problem("Up next, Glacier, see HTTP://X.EXAMPLE for more.", GLACIER) == "it has an address in it"
    assert problem("Up next, Glacier, see WWW.EXAMPLE.COM.", GLACIER) == "it has an address in it"


def test_a_name_with_a_curly_possessive_is_the_name_and_one_that_is_not_in_the_facts_is_not() -> None:
    assert problem("Up next, Glacier, which is Aurora Vale’s best.", GLACIER) == ""
    assert problem("Up next, Glacier, which is Iceland’s best.", GLACIER) == "it has the name Iceland’s, which is not in the facts"
    assert problem("Up next, Glacier, which is Iceland's best.", GLACIER) == "it has the name Iceland's, which is not in the facts"


def test_a_title_that_is_nothing_but_punctuation_cannot_be_said_by_a_model() -> None:
    assert problem("Up next, a nice song by Aurora Vale.", Facts.of("???", "Aurora Vale")) == "it does not say which song"


def test_two_groups_of_brackets_are_both_taken_off_and_what_is_between_them_stays() -> None:
    facts = Facts.of("Glacier (Live) Part 2 (Remastered)", "Aurora Vale")
    assert problem("Up next, Glacier Part 2 by Aurora Vale.", facts) == ""
    assert problem("Up next, Glacier by Aurora Vale.", facts) == "it does not say which song"


def test_facts_are_cleaned_and_cut_to_the_length_that_is_said() -> None:
    facts = Facts.of("  A\tSong\n", "x" * 150, None, "w" * 200)
    assert facts.title == "A Song"
    assert len(facts.artist) == 100 and facts.album == "" and len(facts.why) == 160
    longest = Facts.of("t" * 150, "a" * 150, "b" * 150, "w" * 200)
    assert (len(longest.title), len(longest.artist), len(longest.album), len(longest.why)) == (100, 100, 100, 160)


def test_facts_are_one_text_and_a_set_of_lowercase_words() -> None:
    assert GLACIER.text() == "Glacier Aurora Vale Northern Lights You played it 41 times in 2023 and not since March 2024"
    assert {"glacier", "aurora", "vale", "41", "2023", "march", "you"} <= GLACIER.vocabulary()
    assert Facts.of("It's a Don't-Stop").vocabulary() == {"it's", "a", "don't-stop"}
    assert Facts.of("Song").text() == "Song", "what was not counted is not there"


@pytest.mark.parametrize("raw,limit,expected", [
    ("a\x00b\x1fc\x7fd", 10, "a b c d"),
    ("  many   spaces \n and\tlines ", 100, "many spaces and lines"),
    ("abcdefghij", 5, "abcde"),
    ("abcde fghij", 6, "abcde"),
    (None, 5, ""),
    (12345, 3, "123"),
])
def test_clean_makes_text_fit_to_be_said_and_shown(raw: object, limit: int, expected: str) -> None:
    assert clean(raw, limit) == expected


# ------------------------------------------------------------------------------------------------------------------------- the DJ's own sentence


def test_the_sentence_names_the_song_the_artist_and_what_was_counted() -> None:
    assert sentence(GLACIER, 0) == "Up next: Glacier, by Aurora Vale. You played it 41 times in 2023 and not since March 2024."


def test_a_song_with_no_artist_or_no_count_is_still_said() -> None:
    assert sentence(Facts.of("Glacier"), 0) == "Up next: Glacier."
    assert sentence(Facts.of("Glacier", "Aurora Vale"), 1) == "Coming up: Glacier, by Aurora Vale."
    assert sentence(Facts.of("Glacier", "", "", "A song you have not heard"), 2) == "Next: Glacier. A song you have not heard."


def test_the_sentence_starts_in_turn_by_the_number_of_the_song() -> None:
    starts = [sentence(Facts.of("Glacier"), seed).split(":")[0] for seed in range(len(OPENINGS) * 2)]
    assert starts == list(OPENINGS) * 2
    assert len(set(starts)) == 4


def test_a_reason_that_ends_with_a_full_stop_does_not_get_a_second_one() -> None:
    assert sentence(Facts.of("Glacier", "Aurora", "", "Played often. "), 0) == "Up next: Glacier, by Aurora. Played often."


def test_a_reason_that_would_make_it_too_long_is_left_out_and_the_song_is_still_said() -> None:
    title, artist = "T" * 100, "A" * 100
    said = sentence(Facts.of(title, artist, "", "r" * 100), 0)
    assert said == f"Up next: {title}, by {artist}."
    assert len(said) == 215 and "rrr" not in said


def test_a_reason_is_said_when_the_whole_just_fits_in_what_may_be_said_and_left_out_by_one_more_letter() -> None:
    base = len(f"Up next: {'T' * 100}, by {'A' * 50}.")
    assert base == 165
    fits = sentence(Facts.of("T" * 100, "A" * 50, "", "r" * (MAX_LENGTH - base - 2)), 0)  # (the space before it and the full stop after it are the two)
    assert len(fits) == MAX_LENGTH and fits.endswith("r.")
    over = sentence(Facts.of("T" * 100, "A" * 50, "", "r" * (MAX_LENGTH - base - 1)), 0)
    assert len(over) == base and "r" not in over


def test_what_the_dj_says_itself_always_passes_the_checks_that_a_model_has_to() -> None:
    for facts in (GLACIER, Facts.of("99 Problems", "Jay-Z", "The Black Album", "You played it 7 times this month"), Facts.of("Glacier (Live)", "Aurora Vale"), Facts.of("Don't Stop Believin'", "Journey")):
        for seed in range(4):
            assert problem(sentence(facts, seed), facts) == "", (facts, seed)


# ------------------------------------------------------------------------------------------------------------------------- a model's answer


def test_what_a_model_said_is_kept_to_the_length_of_two_thousand_letters_and_no_more() -> None:
    assert len(tidy("a" * 3000)) == 2000 and len(tidy("word " * 500)) <= 2000 and len(tidy("word " * 500)) > 1990


def test_quotation_marks_a_model_put_round_its_answer_are_taken_off() -> None:
    assert tidy('"Up next, Glacier."') == "Up next, Glacier."
    assert tidy("“Up next, Glacier.”\n") == "Up next, Glacier."
    assert tidy("'Up next, Glacier.'") == "Up next, Glacier."
    assert tidy("Up next,\n\nGlacier.") == "Up next, Glacier."
    assert tidy(None) == ""


def test_an_answer_that_names_the_song_and_adds_nothing_is_allowed() -> None:
    assert problem("Up next, Glacier by Aurora Vale. You played it 41 times in 2023.", GLACIER) == ""
    assert problem("Here is Glacier, a song you have played 41 times.", GLACIER) == ""


@pytest.mark.parametrize("text,said", [
    ("Glacier", "it is too short"),
    ("Glacier" + " ok" * 90, "it is too long"),
    ("Up next, Glacier 🎵 by Aurora Vale.", "it uses a character that is not a letter, a number or ordinary punctuation"),
    ("Up next, Glacier <b>now</b>.", "it uses a character that is not a letter, a number or ordinary punctuation"),
    ("Up next, Glacier * by Aurora Vale.", "it uses a character that is not a letter, a number or ordinary punctuation"),
    ("Up next, Glacier, see http://x.example for more.", "it has an address in it"),
    ("Up next, Glacier, see www.example.com.", "it has an address in it"),
    ("Up next, Glacier, which you played 42 times.", "it has the number 42, which is not in the facts"),
    ("Up next, Glacier from 1999.", "it has the number 1999, which is not in the facts"),
    ("Up next, Glacier, which you played forty times.", "it has the number forty, said in words, which is not in the facts"),
    ("Up next, Glacier, a song you played once.", "it has the number once, said in words, which is not in the facts"),
    ("Up next, Glacier, the first of two.", "it has the number first, said in words, which is not in the facts"),
    ("Up next, Glacier by Aurora Vale from Iceland.", "it has the name Iceland, which is not in the facts"),
    ("Up next, Glacier by Aurora Vale, with Bjork.", "it has the name Bjork, which is not in the facts"),
    ("Up next, a song by Aurora Vale from Northern Lights.", "it does not say which song"),
    ("Up next, a glacial song by Aurora Vale.", "it does not say which song"),
])
def test_an_answer_that_may_not_be_said_is_refused_and_says_why(text: str, said: str) -> None:
    assert problem(text, GLACIER) == said


def test_the_length_limits_are_at_the_numbers_they_are_said_to_be() -> None:
    facts = Facts.of("Glacier")
    seven = "Glacier"  # (7 characters)
    assert len(seven) == MIN_LENGTH - 1 and problem(seven, facts) == "it is too short"
    eight = "Glacier."
    assert len(eight) == MIN_LENGTH and problem(eight, facts) == ""
    filler = "Glacier " + "x" * (MAX_LENGTH - len("Glacier "))
    assert len(filler) == MAX_LENGTH and problem(filler, facts) == ""
    assert problem(filler + "x", facts) == "it is too long"


def test_a_name_at_the_start_of_a_sentence_is_a_sentence_and_not_a_name() -> None:
    assert problem("Up next, Glacier. Enjoy it with the windows down.", GLACIER) == ""
    assert problem("Up next, Glacier! Enjoy it. Relax now?", GLACIER) == ""
    assert problem("Up next, Glacier: Enjoy it.", GLACIER) == ""


def test_a_name_that_is_in_the_facts_may_be_used_in_any_case_and_with_an_s() -> None:
    assert problem("Up next, Glacier, which is Aurora Vale's best.", GLACIER) == ""
    assert problem("Up next, glacier, from Northern Lights.", GLACIER) == ""
    assert problem("The song for March is Glacier, and it has been a long time.", GLACIER) == ""


def test_a_number_that_is_in_the_facts_may_be_said_in_digits_and_in_words_if_the_word_is_in_them() -> None:
    assert problem("Up next, Glacier, which you played 2023 times.", GLACIER) == "", "(the check is of the numbers, not of what they count)"
    facts = Facts.of("Two Doors Down", "Sam", "", "Played ten times")
    assert problem("Up next, Two Doors Down, which you played ten times.", facts) == ""
    assert problem("Up next, Two Doors Down, which you played twelve times.", facts) == "it has the number twelve, said in words, which is not in the facts"
    assert problem("Up next, Two Doors Down, which was number 1 here.", facts) == "it has the number 1, which is not in the facts"


ALLOWED = ".,;:!?'’‘“”\"()&/-–—%"
NOT_ALLOWED = "<>*#@[]{}|\\~`^+=$_©®™•…→♥"
NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty "
                "ninety hundred thousand million billion dozen once twice thrice first second third fourth fifth sixth seventh eighth ninth tenth").split()


def test_every_mark_of_ordinary_punctuation_is_allowed_and_nothing_else_is() -> None:
    assert set(ALLOWED) == set(PUNCTUATION)
    for mark in ALLOWED:
        assert problem(f"Up next, Glacier {mark} by Aurora Vale.", GLACIER) == "", mark
    for mark in NOT_ALLOWED:
        assert problem(f"Up next, Glacier {mark} by Aurora Vale.", GLACIER) == "it uses a character that is not a letter, a number or ordinary punctuation", mark


@pytest.mark.parametrize("word", NUMBER_WORDS)
def test_every_number_said_in_words_that_is_not_in_the_facts_is_refused(word: str) -> None:
    assert problem(f"Up next, Glacier by Aurora Vale, and {word} more.", GLACIER) == f"it has the number {word}, said in words, which is not in the facts"
    assert problem(f"Up next, Glacier by Aurora Vale, and {word}'s more.", GLACIER) == f"it has the number {word}'s, said in words, which is not in the facts"
    said_in_the_facts = Facts.of("Glacier", "Aurora Vale", "", f"Played {word} times")
    assert problem(f"Up next, Glacier by Aurora Vale, played {word} times.", said_in_the_facts) == ""


@pytest.mark.parametrize("mark", ".!?:")
def test_a_capital_after_the_end_of_a_sentence_is_a_new_sentence(mark: str) -> None:
    assert problem(f"Up next, Glacier{mark} Enjoy it.", GLACIER) == ""
    assert problem("Up next, Glacier, Enjoy it.", GLACIER) == "it has the name Enjoy, which is not in the facts"
    assert problem("Up next, Glacier; Enjoy it.", GLACIER) == "it has the name Enjoy, which is not in the facts"


def test_a_title_with_a_square_bracket_may_be_said_without_it() -> None:
    facts = Facts.of("Glacier [Remastered 2011]", "Aurora Vale")
    assert problem("Up next, Glacier by Aurora Vale.", facts) == ""
    assert problem("Up next, another song by Aurora Vale.", facts) == "it does not say which song"


def test_a_title_with_a_bracket_may_be_said_without_it() -> None:
    facts = Facts.of("Glacier (Live at Home)", "Aurora Vale")
    assert problem("Up next, Glacier by Aurora Vale.", facts) == ""
    assert problem("Up next, Glacier Live at Home by Aurora Vale.", facts) == ""
    assert problem("Up next, another song by Aurora Vale.", facts) == "it does not say which song"


def test_the_song_may_be_named_with_other_punctuation_and_other_case() -> None:
    facts = Facts.of("Don't Stop Believin'", "Journey")
    assert problem("Here is DON'T STOP BELIEVIN' by Journey.", facts) == ""
    assert problem("Here is Dont Stop Believin by Journey.", facts) == "it has the name Dont, which is not in the facts", "(a different spelling is a different name to the check, and the DJ's own sentence is said instead)"
