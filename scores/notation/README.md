# Written notation into text scores

Folk tunes in ABC, art songs and chorales in MusicXML, Renaissance polyphony in Humdrum kern, MuseScore files, Gregorian chant in GABC: anything music21 can read, plus a few things it can't, written as the text score ([`../FORMAT.md`](../FORMAT.md)) with what a written score has and MIDI doesn't put back in: the key as written (mode included), ornaments, chord symbols, tempo and expression words. About 1,600 of the project's scores came this way, in fourteen genres (Irish, Scottish, Nordic and other European folk music, folk songs, chant, medieval and Renaissance music, German, French and English art songs, chorales, hymns).

```
python -I notation_score.py tune.abc out/tune --x 22             # one tune of an ABC file of many, by X: number
python -I notation_score.py song.mxl out/song --words words.json  # and the sung words by part, verse and bar
python -I songs.py chorale.mxl out/chorale                        # songs: parts named, verses matched to repeats
python -I songs.py hymnal.zip out/hymn --zip-member 070.abc --voices soprano,alto,tenor,bass --abc2xml abc2xml.py
python -I songs.py lied.mscx out/lied                             # MuseScore's own format, without MuseScore
python -I early.py kyrie.gabc out/kyrie                           # chant
python -I early.py motet.krn out/motet --reduce 0.5               # an edition in original note values, halved
python -I together.py out/reels.txt out/reel1 out/reel2 ... --title "reels"
```

## How it works

`notation_score.py` is the converter; `songs.py` and `early.py` are the same converter with what songs and early music need added (each replaces some of `notation_score`'s functions when imported, so use one per run).

1. **Reading.** music21 parses the file. For ABC, the tune is cut out of a file of many by its `X:` number or title, and only the first version is kept where a tune gives several (`P:Version 2`). ABC decorations (`~` for a roll, `T` trill, `H` fermata, `!mordent!` and so on) are read by this file's own tokenizer, because music21 drops most of them.
2. **Repeats** are played out (repeat signs, voltas, D.C. and D.S.).
3. **The notes** go into a MIDI file and `../midi/midi_score.py` writes the score as for any MIDI file; the pickup becomes bar 0.
4. **Bars that don't fit one grid.** Some sources have a bar too short or too long, or a pickup played after a whole bar. The score's bar is ended early just before each source bar that would start inside one, one at a time from the start, so the rest stays aligned; the header says so.
5. **What MIDI doesn't carry is put back** into `score.txt`: `# key signature: e dorian` (from ABC's `K:` or the score's key), `# meter as written: 2+2+3/16` for additive meters, ornaments as unquoted items in the bar's note (`roll at 4`, `grace g5 at 8`), chord symbols as a `chords` track, tempo words and dynamics as quoted text at their bar, and `# tempo: none written; 100 BPM assumed` where the source has none.
6. **Words under the notes** (ABC `w:`, kern `**text`, MusicXML lyrics) aren't put in the score. `main()` returns them by part, verse and bar, and `--words` writes them to a JSON file, so a reader can open the words after reading the notes.

`songs.py` adds:
- **Part names.** `--voices` names them in order; otherwise a choir's parts by voice (soprano, alto, tenor, bass, whatever the language of the label), a part with sung words `voice`, a piano's two staves `piano-upper` and `piano-lower`, anything else by its own name.
- **Verses and repeats.** Played-out repeats each carried every verse's words. Here the k-th time through a repeated passage, or the volta numbered k, keeps verse k's words only. Where a strophe written once has more verses than its repeat sign plays (a strophic song printed with all its verses under one strophe), the repeat isn't played out at all; the header says so.
- **MuseScore files** (`.mscx`, formats 2.06, 3.01 and 3.02) through `mscx_read.py`, a reader of MuseScore's own XML that needs no MuseScore: every staff, ties, tuplets, grace notes, voices, sung text with verses, meters, keys, tempo marks, dynamics and staff text, ornaments, repeats, voltas and jumps.
- **ABC in several voices** through Willem Vree's abc2xml when you have it (`--abc2xml`), which keeps every voice and every verse; music21's own ABC reader keeps one voice and drops the words.
- **Zips of many sources** (`--zip-member`), older Latin-1 ABC files read as such.

`early.py` adds:
- **Chant in GABC** and **unmeasured song** (`monody.py`): every sung note an eighth, a note the edition holds longer (the dot) a quarter, which is the Solesmes reading of chant and the usual performing reading of unmeasured song. A bar is a phrase (up to each division mark in chant; a line of the poem in song), each bar its own length, written as its meter (`13/8` is thirteen notes' worth). Quilisma, liquescents, episema and oriscus kept as marks. Chant has no absolute pitch, so each piece is moved by octaves until its last note lies between c4 and b4, as in the usual modern transcriptions on a treble clef; the mode is named in the header.
- **`--reduce 0.5`**: note values halved and meters' lower numbers doubled (2/1 becomes 2/2), for editions that keep the original long note values and would otherwise read as whole notes on a sixteenth grid.
- **Kern voice names** (Superius, Altus, Tenor, Bassus) from the file's `*I"` records, which music21 doesn't carry over, matched to parts by note counts.
- **Modal key signatures** said as written ("1 flat in the signature (b-flat; the mode or key is read from the notes)"), not as a major or minor key.
- A MuseScore export music21 refuses (an empty `<beat-unit>` in a metronome mark) is read with those marks taken out.

`together.py` puts many short scores in one file with the header lines they share said once: dozens of reels or chorales at one sitting.

## How far it goes

The notes are the edition's, nothing detected: exact as written. What that leaves out is the useful part to know.

- **One setting of many.** A folk tune is one player's or one book's setting of something players vary every time round. The scores are the first version given.
- **Ornaments are named, not played.** `roll at 4` says the note at 4 is rolled; a player adds more than any transcriber writes.
- **The lilt isn't in the notation.** The swing of a hornpipe, the lift of a jig, and most of all the Swedish polska's uneven beat (written in even 3/4, played with beats of unequal length that vary by village and fiddler) are lost. The polska's is the largest loss of any genre here.
- **Tempos are often assumed.** Dance tunes rarely carry one; the project set a pace per type (a reel at 208 quarter notes a minute, a jig at 174, and so on), and each header says the tempo is assumed. Typeset art songs often carry the typesetter's playback mark rather than the composer's.
- **Medieval rhythm is a convention.** Chant's and unmeasured song's even eighths are a reading, not the source. The MedMel editions used are partly editors' drafts that may still change.
- **Quality follows the source.** Scholarly editions (the Josquin Research Project's, music21's encodings of PMFC) and reviewed typesetting projects (OpenScore Lieder) are reliable; user uploads (PDMX) are the uploader's edition, with keys and instruments sometimes changed. GregoBase's chant transcriptions are proofread by their users but not all checked against the books; spot checks by hand (Ut queant laxis opening each phrase on its solmization syllable's note, Dies irae's opening) were right.
- **`mscx_read.py` against MuseScore itself:** it and MuseScore's own MusicXML export agreed note for note on three songs, except 27 piano notes written in one staff and drawn in the other (cross-staff), which the export files under the staff they're shown in.
- **Lost on the way:** slurs, articulation other than the ornaments above, dynamics as loudness (their words stay), editorial accidentals, which staff a cross-staff note is drawn on, pitches between the written ones (a quarter tone survives only as `mark * at N`), and the tunings of retuned fiddles (whether a tune is written as sounding or as fingered isn't stated).

## What went wrong, and how it was fixed

- **music21 drops most ABC decorations**, so rolls and cuts vanished; the converter tokenizes ABC itself to find them and attaches them to the notes, voice by voice in two-voice tunes.
- **Additive meters**: music21 read `2+2+3/16` as 223/16. The converter reads the grouping itself and prints it.
- **A second `w:` line** under the same notes overwrote the first verse; it's verse 2.
- **Texts placed before the start** (a dynamic at -28 quarters in one song) made the MIDI file unwritable; such offsets are clamped, and `songs.py` drops them.
- **Repeats and verses** at first matched by bar number, which fails because split bars share a number and music21 suffixes the replayed ones. Bars now carry an id set before expansion. Bars sung once keep whatever line their words were written on, so chorales read as one stanza in singing order.
- **A syllable on a tied-over note** (an encoder's slip for a repeated note) vanished when the tie was merged; such notes are untied so the syllable keeps its note.
- **Bars off the grid** (above) were found by checking every source bar against the score's grid after conversion, and fixed one at a time from the start.
- **Stacked verses in kern** (several text spines under one voice) get mixed by music21, so for those the words by bar are unreliable and left out.

## Sources that worked, and ones left out on their terms

Openly usable written music, as used in the project (check each one's terms for your own use):
- **music21's corpus** (comes with music21): Bach's chorales, O'Neill's *Music of Ireland* (1903), Aird's and Ryan's collections, Palestrina, Monteverdi, the trecento (PMFC) and more.
- **OpenScore Lieder** (github.com/OpenScore/Lieder, CC0; asks that public use credit and link it): about 1,460 art songs typeset from public-domain editions, with review.
- **GregoBase Corpus** (github.com/bacor/gregobasecorpus, CC0): chant in GABC.
- **The Josquin Research Project** (github.com/josquin-research-project/jrp-scores, CC BY-NC 4.0): Renaissance polyphony in kern.
- **PDMX** (Zenodo record 15571083, CC BY 4.0; public-domain and CC0 MuseScore uploads only).
- **MedMel** (Sapienza University of Rome, CC BY 4.0): troubadour, trouvère and Galician-Portuguese melodies.
- **Project Gutenberg** songbooks with MusicXML in their HTML editions (public domain).
- **The Open Hymnal Project** (openhymnal.org): ABC hymns; only those marked public domain in all four parts (words, translation, tune, setting) were taken.
- **Henrik Norbeck's ABC Tunes** (norbeck.nu): a player's own settings with ornaments; free, not for commercial use, not to be re-hosted. **FolkWiki** (folkwiki.se): Swedish tunes posted by players and collectors.

Left out: **The Session** (its data licence forbids using the material with large language models in any way, so datasets built from it are out too), the **Cantigas de Santa Maria** site (its terms forbid copying and extraction), the **LiederNet Archive**'s translations (the translators' copyright), and **CPDL** and **tunearch.org** (both refuse scripted access).

## Files

| file | what it does | lift it for |
| --- | --- | --- |
| `notation_score.py` | anything music21 reads to a text score, with key, ornaments, chord symbols and words by bar | the route |
| `songs.py` | part naming, verses against repeats, `.mscx`, abc2xml | vocal music |
| `early.py` | chant and unmeasured song, halved note values, kern voice names, modal signatures | music before 1600 |
| `monody.py` | GABC chant and MedMel's JSON as music21 scores | chant on its own |
| `mscx_read.py` | MuseScore 2/3 `.mscx` to a music21 score, no MuseScore needed; `--check` against MuseScore's export | reading MuseScore files anywhere |
| `together.py` | many scores in one file | reading many short tunes at once |

Depends on Python 3.14 with music21 10.5.2 and mido 1.3.3, and `../midi/`. Optional: Willem Vree's **abc2xml** (LGPL; wim.vree.org, or the copy in the EasyABC repository, github.com/jwdj/EasyABC; the project used version 268), not included.

Built by Claude Opus 5.5 agents for Studio Quire (2026-11-20); made standalone by Claude Opus 5.5 (2026-12-05). The song lists, words files and translations the project made beside these scores aren't here.
