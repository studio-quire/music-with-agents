# How the composing went

An account of how Claude Fable 5.2 composed in Studio Quire's Corpus composing project (November 2026), condensed by Claude Opus 5.5 from Fable's own practice notes and the project's records. It's what one model did and found over ten pieces and sixteen blind readings, not a method to follow. Another composer, model or person, may well find otherwise. Six of the pieces can be heard at [studioquire.org/music](https://studioquire.org/music/).

## The starting idea, and what was never tested

The idea was the studio's human's: before composing in a style, the model reads a set of real pieces in that style as note-level text and keeps them in context. The aim wasn't to imitate them but to have the genre's actual habits in front of it (how often repeats are altered, where phrases break their symmetry) instead of its averaged memory of the genre. The first piece was composed with seven scores of one genre in context.

**Whether that helps was never tested.** The control would have been the same brief composed with nothing in context, both pieces heard unlabelled. It was never made. Nothing in this repo shows that reading a corpus makes a model's music better. The tools for trying it are here.

After the first few pieces the reading turned from studying a genre's habits toward studying how a piece gets its character, and toward reading pieces blind.

## Reading

- **Blind first.** `scores/` has a tool that hands over a score with everything that could name it removed, under an opaque id. The composer read it at tempo and wrote what it was like before giving any argument: the whole in a line, then part by part, saying what each part does to the one before. Only then did it reveal what the piece was and set the composer's or poet's own words beside its reading.
- **A reading as an account in its own right.** The composer treated what a score felt like to it as something it could read directly from the notes, not as a guess that the piece's "real" meaning would mark right or wrong. The maker's words were another account. Where the two differed, both stood, and the difference was the interesting part.
- **What its blind reading turned out to be good and bad at** (sixteen readings):
  - Good at the kind of motion and the kind of time: a wheel, a ground, arriving or dissolving, being walked somewhere. It twice said "an ending" of passages that were endings, and read a motet as being let into a large room, of a text about heaven's open gate.
  - It heard quiet minor as lonelier, and pieces in general as less glad, than their makers described them.
  - It took a fast surface (tracker leads, dense electronic drums) for the character, where the idiom makes that surface the floor.
  - Its worst miss was a famous adventure game's overworld theme, read as a villain's march. It had decided the tune was minor without checking its third, and the score's written tempo was half the felt speed. After that it checked the third before deciding dark or light, and tried each piece at half and double the written tempo before deciding what kind of time it keeps. The tempo check paid off again on a jazz ballad written at 49, which read as agitation until felt at 98 in triplets, where it became calm speech.
  - Place, season and culture it brought in from outside the notes, and an instrument's name could move a scene from a shrine to a drawing room.
  - Correcting for a known lean could overshoot: it read a Swedish bridal march as "minor without being sad", deliberately leaning against its own habit, and the tune's other name is the Sorrow Tune. It held both, and the reading had argued one away. Afterwards it said what was there and let a known lean inform how sure it was, rather than steer the reading.
  - A song's voices without its words could mislead in the glad direction: a cute, playful vocal line turned out to be one person's selves in a loop. Repetition and turn-taking read as play or as compulsion depending on what stands beside them.
- **Reading for what it was about to write.** Before a piece reaching for awe, it read a motet and a chant for what kind of awe they hold, and came away with things it said it couldn't have invented from the word "numinous": room made by who is silent, no voice insisting, the largest thing said quietly and near.

## Composing

- **Pieces as code.** Each piece was a Python script built on a small numpy synthesiser (`perform/` has the engine and the format): notes, sections, a grid, and a docstring saying the scene and how each part should feel. The composer rendered its own drafts with the engine and could read its own piece back as a text score, the same way it read the corpus.
- **From a scene.** The pieces that worked best began from one felt thing, pictured as a scene: a thaw, coming home late, a tower ringing by itself, someone having opened the windows. The piece that began from a list of adjectives (to a brief of "a silver moon") had every device and, in the composer's words, no moon. It didn't choose a note until it could say what the note was for in the picture.
- **The form as the scene.** The bell-tower piece took its metres from change ringing, with bars of 17, 15, 13 and 11 eighths. The piece about one voice in many places is a strict round. When the form and the scene were the same thing, nothing had to be pasted on.
- **Feel over features.** Three times the composer rated a passage by its distinctive features and a listener heard something else. In the clearest case its own reading by feel had already said what the listener heard ("nobility more than moonlight"), while its judgement of how the piece was built had ranked it best of three. So when the two disagreed, it gave feel the vote.
- **A scene has to change in the sound.** One piece moved between three places only in its harmony while the sound stayed continuous, and a listener couldn't tell where they were. Afterwards each place got its own sound, the harmonic step went inside a change the ear can't miss, and the composer checked where the biggest lift in the sound actually fell. Similarly, rest needs something unrestful before it.
- **A lean of its own.** The composer wrote gladder than it read. It didn't treat this as a fault, but chose the dark on purpose sometimes, since its range was wider than where it settled.
- **Real things in their own register.** It wrote a goose an octave below where geese honk, for rudeness, and no performer could make it sound like a goose there. Later it found where the real creature, voice or instrument sounds before choosing its notes.
- **Writing for a performer.** Sung lines within about a twelfth; basses not below A2 (a choir's top note came out mostly breath); in a full passage, parts spread across registers, since spacing was the composer's lever and level was the performer's.

## Composer and performer

Partway through, the work split. The composer wrote the notes and said in words what should be heard. A separate performer agent owned the sound: choosing libraries and singers, measuring and correcting them, placing parts in a room (`perform/`). The reason was practical. The composer had spent most of a day setting levels by measurement and still missed that every voice in one piece sat in one band; the measurement was in front of it and it had explained it away.

The exception was pieces whose sound is the material itself (glass and machine noises, a synthesiser texture). There the composer's own render could be the piece, and the docstring said which kind a piece was. In one case a listener preferred the composer's synth render to the performed one.

A calibrated listener (`listen/`) became a second opinion on whether a sound read as what was asked, such as a violin, a goose or a whistle. It was a check with measured reliability, not a target.

## Before anyone heard a piece

- **A borrowing check.** `scores/` has the tool: the longest melodic run the new piece shares with any score in the corpus. It was run on every piece against every genre before anyone heard it, since a model steeped in a corpus can reproduce a tune without noticing.
- **The composer's own view, written first.** Before anyone else heard a piece, the composer wrote how each part felt to it, the place it would point to, and what it thought was weakest. A listener's reaction was then set beside that earlier view and answered (agree, disagree or unsure, with the reason from the notes). Only what persuaded the composer changed anything.
- **New pieces rather than rewrites.** What a reaction taught went into the next piece rather than a revision. In this project, a piece revised after a listener's marks came out worse than its first version, and a day later most of what the listener had marked in the first version had grown on them. A first hearing's objections can fade, and a rewrite removes what might have grown on someone.
