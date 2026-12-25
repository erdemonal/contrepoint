import unittest

from transform.build import (
    Builder,
    credit_scope,
    decode_wiki_target,
    entity_wikilinks,
    expanded_fields,
    fold_name,
    listing_sections,
    performed_parts,
    primary_listing_tracks,
    strip_presentation_quotes,
    titles_equivalent,
)


class ParsingTests(unittest.TestCase):
    def test_presentation_quotes_and_whitespace(self) -> None:
        self.assertEqual(strip_presentation_quotes('  "You\'ve Got a Way"  '), "You've Got a Way")
        self.assertEqual(strip_presentation_quotes('" Djadja "'), "Djadja")
        self.assertEqual(strip_presentation_quotes('"On The Ground (by Rosé)'), "On The Ground (by Rosé)")
        self.assertEqual(strip_presentation_quotes('"Gone" (by Rosé)'), "Gone (by Rosé)")

    def test_internal_quotes_are_preserved(self) -> None:
        self.assertEqual(strip_presentation_quotes('Robert John "Mutt" Lange'), 'Robert John "Mutt" Lange')
        self.assertEqual(strip_presentation_quotes('World Tour "Born Pink"'), 'World Tour "Born Pink"')
        self.assertEqual(fold_name("Robert John “Mutt” Lange"), fold_name('Robert John "Mutt" Lange'))

    def test_performed_annotation(self) -> None:
        self.assertEqual(performed_parts('"Hard To Love (by Rosé)'), ("Hard To Love", "Rosé"))
        self.assertEqual(performed_parts('"Let It Be" (by The Beatles)'), ("Let It Be", "The Beatles"))

    def test_trailing_title_punctuation(self) -> None:
        self.assertTrue(titles_equivalent("Man! I Feel Like a Woman!", "Man! I Feel Like A Woman"))
        self.assertFalse(titles_equivalent("Djadja (Loredana Remix)", "Djadja"))

    def test_encoded_wiki_targets_are_decoded(self) -> None:
        self.assertEqual(decode_wiki_target("Hyp%C3%A9"), "Hypé")
        self.assertEqual(decode_wiki_target("J%27ai_mal_(Part_1)"), "J'ai mal (Part 1)")
        fields = expanded_fields([
            {"type": "data", "data": {"source": "previous1", "value": '<a href="/wiki/Hyp%C3%A9">Hypé</a>'}},
            {"type": "data", "data": {"source": "previous1", "value": '<a href="/wiki/Doggy">Doggy</a>'}},
        ])
        self.assertEqual(fields["previous1"], ["[[Hypé]]"])

    def test_instrumental_note_stays_on_the_track_title(self) -> None:
        wikitext = """== Track listing ==
{|
|-
!1
|"[[How You Like That (song)|How You Like That]]"
|3:01
|-
!2
|"[[How You Like That (song)|How You Like That]]" (Instrumental)
|3:01
|}
"""
        sections = listing_sections(wikitext)
        self.assertEqual(sections[0][1][0][0], "How You Like That")
        self.assertEqual(sections[0][1][1][0], "How You Like That (Instrumental)")

    def test_file_links_are_not_entity_links(self) -> None:
        value = '[[File:Djadja cover.jpg|60px|link=Djadja]] "[[Djadja#Single|Djadja]]"'
        self.assertEqual(entity_wikilinks(value), [("Djadja", "Djadja", "Single")])

    def test_credit_scope_reads_titles_tracks_and_all_tracks(self) -> None:
        self.assertEqual(credit_scope('Teddy, Bekuh Boom ("Lalisa")'), ("Teddy, Bekuh Boom", {"title": "Lalisa"}))
        self.assertEqual(credit_scope("Vince, Kush, VVN, Teddy (track 1)"), ("Vince, Kush, VVN, Teddy", {"tracks": [1]}))
        self.assertEqual(credit_scope("TEDDY (track 1, 2)"), ("TEDDY", {"tracks": [1, 2]}))
        self.assertEqual(credit_scope("TEDDY, Bekuh Boom (all tracks)"), ("TEDDY, Bekuh Boom", {"all": True}))
        self.assertEqual(
            credit_scope("Caroline Ailin, [[Jisoo]], Nolan Lambroza"),
            ("Caroline Ailin, [[Jisoo]], Nolan Lambroza", {}),
        )

    def test_square_two_track_link_keeps_the_acoustic_whistle(self) -> None:
        tracks = primary_listing_tracks(
            """== Track listing ==
{|
|-
!1
|"[[Playing With Fire]]"
|3:17
|-
!3
|"[[Whistle (Acoustic ver.)|Whistle]]" (휘파람; acoustic version)
|3:52
|}
"""
        )
        self.assertEqual(tracks[1], ("Whistle (휘파람; acoustic version)", "Whistle (Acoustic ver.)"))


class ResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.builder = Builder()
        cls.builder.load()
        cls.builder.build_pages()

    def referent(self, wiki: str, raw: str, slot: str, fallback: str) -> list[str]:
        return self.builder.referents(wiki, raw, slot, fallback, commas=True)

    def test_quoted_bsides_reuse_song_pages(self) -> None:
        raw = '"You\'ve Got a Way"\n"If It Don\'t Take Two"\n"Man! I Feel Like a Woman!"\n"(If You\'re Not in It for Love) I\'m Outta Here!"'
        found = self.referent("shaniapedia", raw, "work", "https://schema.org/MusicComposition")
        self.assertEqual(
            found,
            [
                "https://w3id.org/contrepoint/id/song/shaniapedia/219",
                "https://w3id.org/contrepoint/id/song/shaniapedia/419",
                "https://w3id.org/contrepoint/id/song/shaniapedia/169",
                "https://w3id.org/contrepoint/id/song/shaniapedia/245",
            ],
        )

    def test_performed_works_keep_covers_and_originals_apart(self) -> None:
        self.builder.current_page = ("blackpink", 8513)
        found = self.referent(
            "blackpink",
            '"Gone" (by Rosé)<br>"On The Ground (by Rosé)<br>"Hard To Love (by Rosé)<br>"Let It Be" (by The Beatles)',
            "work",
            "https://schema.org/MusicComposition",
        )
        self.builder.current_page = None
        self.assertEqual(found[0], "https://w3id.org/contrepoint/id/song/blackpink/14493")
        self.assertEqual(found[1], "https://w3id.org/contrepoint/id/song/blackpink/14492")
        self.assertEqual(found[2], "https://w3id.org/contrepoint/id/song/blackpink/24458")
        self.assertNotEqual(found[3], "https://w3id.org/contrepoint/id/song/blackpink/11501")
        self.assertIn("/id/name/blackpink/MusicComposition/", found[3])

    def test_remix_fragment_does_not_collapse_to_original(self) -> None:
        found = self.referent(
            "aya_nakamura",
            '"[[Djadja#Loredana Remix|Djadja (Loredana Remix)]]"',
            "primary",
            "https://schema.org/Thing",
        )
        self.assertEqual(found, ["https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/Djadja%20%28Loredana%20Remix%29"])
        original = self.referent("aya_nakamura", '"[[Djadja#Single|Djadja]]"', "primary", "https://schema.org/Thing")
        self.assertEqual(original, ["https://w3id.org/contrepoint/id/song/aya_nakamura/290"])

    def test_instrumental_track_keeps_its_own_recording(self) -> None:
        listed = [
            subject
            for subject, predicate, obj in self.builder.graph.triples
            if predicate == "https://schema.org/name"
            and subject.startswith("https://w3id.org/contrepoint/id/listed-recording/blackpink/26887/")
            and "instrumental" in obj.casefold()
        ]
        self.assertEqual(len(listed), 1)
        recording_of = [
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == listed[0] and predicate == "https://schema.org/recordingOf"
        ]
        self.assertEqual(recording_of, ["https://w3id.org/contrepoint/id/song/blackpink/28412"])
        self.assertNotIn(
            "https://w3id.org/contrepoint/id/recording/blackpink/28412",
            [
                obj
                for subject, predicate, obj in self.builder.graph.triples
                if predicate == "https://schema.org/item" and obj == listed[0]
            ],
        )

    def test_nested_remix_infobox_does_not_rename_the_original(self) -> None:
        names = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/aya_nakamura/290" and predicate == "https://schema.org/name"
        }
        self.assertEqual(names, {'"Djadja"@und'})
        hype = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/aya_nakamura/222" and predicate == "https://schema.org/name"
        }
        self.assertEqual(hype, {'"Hypé"@und'})
        durations = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/recording/aya_nakamura/290" and predicate == "https://schema.org/duration"
        }
        self.assertEqual(durations, {'"PT2M51S"^^xsd:duration'})

    def objects(self, subject: str, predicate: str) -> set[str]:
        return {
            obj
            for found, pred, obj in self.builder.graph.triples
            if found == subject and pred == predicate
        }

    def test_djadja_remixes_keep_their_own_recordings(self) -> None:
        original = "https://w3id.org/contrepoint/id/recording/aya_nakamura/290"
        original_song = "https://w3id.org/contrepoint/id/song/aya_nakamura/290"
        remixes = {
            "loredana-remix": {
                "title": '"Djadja (Loredana Remix)"@und',
                "duration": '"PT2M52S"^^xsd:duration',
                "date": '"2018-04-07"^^xsd:date',
                "featured": "Loredana",
                "previous": "https://w3id.org/contrepoint/id/song/aya_nakamura/290",
                "next": "https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/Djadja%20%28Afro%20B%20Remix%29",
            },
            "afro-b-remix": {
                "title": '"Djadja (Afro B Remix)"@und',
                "duration": '"PT2M53S"^^xsd:duration',
                "date": '"2018-04-07"^^xsd:date',
                "featured": "Afro B",
                "previous": "https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/Djadja%20%28Loredana%20Remix%29",
                "next": "https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/Pourquoi%20tu%20forces",
            },
            "maluma-remix": {
                "title": '"Djadja (Maluma Remix)"@und',
                "duration": '"PT2M46S"^^xsd:duration',
                "date": '"2020-06-12"^^xsd:date',
                "featured": "Maluma",
                "previous": "https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/40%25",
                "next": "https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/Jolie%20nana",
            },
        }
        original_durations = self.objects(original, "https://schema.org/duration")
        self.assertEqual(original_durations, {'"PT2M51S"^^xsd:duration'})
        original_artists = self.objects(original, "https://schema.org/byArtist")
        original_publication = self.objects(original_song, "https://schema.org/publication")
        recording_ids = set()
        publication_ids = set()
        for slot, expected in remixes.items():
            recording = f"https://w3id.org/contrepoint/id/recording-version/aya_nakamura/290/{slot}"
            publication = f"https://w3id.org/contrepoint/id/publication/aya_nakamura/290/{slot}"
            work = next(iter(self.objects(recording, "https://schema.org/recordingOf")))
            recording_ids.add(recording)
            publication_ids.add(publication)
            self.assertEqual(self.objects(recording, "https://schema.org/duration"), {expected["duration"]})
            self.assertEqual(self.objects(work, "https://schema.org/name"), {expected["title"]})
            self.assertEqual(self.objects(publication, "https://schema.org/startDate"), {expected["date"]})
            self.assertIn(publication, self.objects(recording, "https://schema.org/publication"))
            self.assertIn(expected["previous"], self.objects(work, "https://w3id.org/contrepoint/previousItem"))
            self.assertIn(expected["next"], self.objects(work, "https://w3id.org/contrepoint/nextItem"))
            featured_roles = {
                artist
                for artist in self.objects(recording, "https://schema.org/byArtist")
                if artist.startswith("https://w3id.org/contrepoint/id/role/featured/aya_nakamura/290/")
            }
            featured_names = set()
            for role in featured_roles:
                for person in self.objects(role, "https://schema.org/byArtist"):
                    featured_names.update(self.objects(person, "https://schema.org/name"))
            self.assertTrue(any(expected["featured"] in name for name in featured_names))
            self.assertTrue(featured_roles.isdisjoint(original_artists))
            self.assertNotIn(expected["duration"], original_durations)
            self.assertNotIn(publication, original_publication)
        original_previous = self.objects(original_song, "https://w3id.org/contrepoint/previousItem")
        original_next = self.objects(original_song, "https://w3id.org/contrepoint/nextItem")
        self.assertNotIn("https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/Pourquoi%20tu%20forces", original_next)
        self.assertNotIn("https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/40%25", original_previous)
        self.assertNotIn("https://w3id.org/contrepoint/id/name/aya_nakamura/Thing/Jolie%20nana", original_next)
        self.assertEqual(len(recording_ids), 3)
        self.assertEqual(len(publication_ids), 3)
        self.assertNotIn("https://w3id.org/contrepoint/id/recording-version/aya_nakamura/290/remix", recording_ids)
        self.assertIn(
            "https://w3id.org/contrepoint/id/recording-version/aya_nakamura/222/remix",
            {subject for subject, predicate, obj in self.builder.graph.triples if predicate == "https://schema.org/duration"},
        )

    def test_encoded_chronology_reuses_existing_song(self) -> None:
        previous = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/aya_nakamura/226"
            and predicate == "https://w3id.org/contrepoint/previousItem"
        }
        self.assertIn("https://w3id.org/contrepoint/id/song/aya_nakamura/222", previous)
        self.assertFalse(any("%C3%A9" in item or "%25C3%25A9" in item for item in previous))

    def test_how_you_like_that_instrumental_is_not_the_original_recording(self) -> None:
        items = []
        for subject, predicate, obj in self.builder.graph.triples:
            if predicate == "https://schema.org/itemListElement" and subject == "https://w3id.org/contrepoint/id/tracklist/blackpink/10987/0":
                items.append(obj)
        recordings = []
        for item in items:
            recordings.extend(
                obj
                for subject, predicate, obj in self.builder.graph.triples
                if subject == item and predicate == "https://schema.org/item"
            )
        names = []
        for recording in recordings:
            names.extend(
                obj
                for subject, predicate, obj in self.builder.graph.triples
                if subject == recording and predicate == "https://schema.org/name"
            )
        self.assertTrue(any("instrumental" in name.casefold() for name in names))
        self.assertIn("https://w3id.org/contrepoint/id/recording/blackpink/28455", recordings)
        self.assertGreater(len(set(recordings)), 1)

    def test_mixed_credit_lists_keep_linked_and_plain_names(self) -> None:
        writers = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/blackpink/26988"
            and predicate == "https://schema.org/creator"
        }
        names = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if predicate == "https://schema.org/name" and subject in writers
        }
        self.assertTrue(any("Dean Ussher" in name for name in names))
        self.assertTrue(any("Wayne Hector" in name for name in names))
        arrangers = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/blackpink/26997"
            and predicate == "https://w3id.org/contrepoint/arranger"
        }
        arranger_names = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if predicate == "https://schema.org/name" and subject in arrangers
        }
        self.assertTrue(any("D-Mile" in name for name in arranger_names))
        call_it = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/blackpink/26990"
            and predicate in {"https://schema.org/creator", "https://schema.org/producer"}
        }
        call_names = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if predicate == "https://schema.org/name" and subject in call_it
        }
        self.assertTrue(any("Elof Loelv" in name for name in call_names))
        self.assertTrue(any("Griff Clawson" in name for name in call_names))
        producers = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/shaniapedia/441"
            and predicate == "https://schema.org/producer"
        }
        producer_names = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if predicate == "https://schema.org/name" and subject in producers
        }
        self.assertTrue(any("Jake Gosling" in name for name in producer_names))

    def test_hype_remix_credit_stays_off_the_original_recording(self) -> None:
        original = "https://w3id.org/contrepoint/id/recording/aya_nakamura/222"
        remix = "https://w3id.org/contrepoint/id/recording-version/aya_nakamura/222/remix"
        role = "https://w3id.org/contrepoint/id/role/featured/aya_nakamura/222/Ayra%20Starr"
        original_artists = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == original and predicate == "https://schema.org/byArtist"
        }
        remix_artists = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == remix and predicate == "https://schema.org/byArtist"
        }
        self.assertNotIn(role, original_artists)
        self.assertIn(role, remix_artists)
        remix_publication = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == remix and predicate == "https://schema.org/publication"
        }
        self.assertIn("https://w3id.org/contrepoint/id/publication/aya_nakamura/222/remix", remix_publication)
        remix_dates = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/publication/aya_nakamura/222/remix"
            and predicate == "https://schema.org/startDate"
        }
        self.assertEqual(remix_dates, {'"2024-03-07"^^xsd:date'})
        original_creators = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/aya_nakamura/222"
            and predicate == "https://schema.org/creator"
        }
        self.assertNotIn("https://w3id.org/contrepoint/id/person/aya_nakamura/263", original_creators)
        names = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == "https://w3id.org/contrepoint/id/song/aya_nakamura/222"
            and predicate == "https://schema.org/name"
        }
        self.assertEqual(names, {'"Hypé"@und'})

    def test_lightstick_versions_keep_their_own_dates(self) -> None:
        product = "https://w3id.org/contrepoint/id/product/blackpink/4856"
        names = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject == product and predicate == "https://schema.org/name"
        }
        self.assertNotIn('"V1"@und', names)
        version_dates = {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if subject.startswith("https://w3id.org/contrepoint/id/product/blackpink/4856/")
            and predicate == "https://schema.org/releaseDate"
        }
        self.assertIn('"2018-05-16"^^xsd:date', version_dates)
        self.assertIn('"2020-11-13"^^xsd:date', version_dates)

    def names_for(self, iris: set[str]) -> set[str]:
        return {
            obj
            for subject, predicate, obj in self.builder.graph.triples
            if predicate == "https://schema.org/name" and subject in iris
        }

    def credited(self, work: str, predicate: str) -> set[str]:
        return {
            obj
            for subject, pred, obj in self.builder.graph.triples
            if subject == work and pred == predicate
        }

    def test_lalisa_album_credits_follow_song_titles(self) -> None:
        lalisa = "https://w3id.org/contrepoint/id/song/blackpink/20252"
        money = "https://w3id.org/contrepoint/id/song/blackpink/20248"
        lalisa_lyricists = self.names_for(self.credited(lalisa, "https://schema.org/lyricist"))
        money_lyricists = self.names_for(self.credited(money, "https://schema.org/lyricist"))
        self.assertTrue(any("Teddy Park" in name for name in lalisa_lyricists))
        self.assertTrue(any("Bekuh Boom" in name for name in lalisa_lyricists))
        self.assertFalse(any("Vince" in name for name in lalisa_lyricists))
        self.assertTrue(any("Vince" in name for name in money_lyricists))
        self.assertTrue(any("Bekuh Boom" in name for name in money_lyricists))
        self.assertFalse(any("Teddy Park" in name for name in money_lyricists))
        lalisa_arrangers = self.names_for(self.credited(lalisa, "https://w3id.org/contrepoint/arranger"))
        money_arrangers = self.names_for(self.credited(money, "https://w3id.org/contrepoint/arranger"))
        self.assertTrue(any(name == '"24"@und' or "24" in name for name in lalisa_arrangers))
        self.assertFalse(any("R.Tee" in name for name in lalisa_arrangers))
        self.assertTrue(any("R.Tee" in name for name in money_arrangers))

    def test_me_and_r_credits_follow_track_numbers(self) -> None:
        flower = "https://w3id.org/contrepoint/id/song/blackpink/26068"
        eyes = "https://w3id.org/contrepoint/id/song/blackpink/26094"
        flower_lyricists = self.names_for(self.credited(flower, "https://schema.org/lyricist"))
        eyes_lyricists = self.names_for(self.credited(eyes, "https://schema.org/lyricist"))
        self.assertTrue(any("Kush" in name for name in flower_lyricists))
        self.assertFalse(any("Kush" in name for name in eyes_lyricists))
        self.assertTrue(any("Vince" in name for name in eyes_lyricists))
        eyes_arrangers = self.names_for(self.credited(eyes, "https://w3id.org/contrepoint/arranger"))
        flower_arrangers = self.names_for(self.credited(flower, "https://w3id.org/contrepoint/arranger"))
        self.assertTrue(any("R.Tee" in name or "R. Tee" in name for name in eyes_arrangers))
        self.assertFalse(any("R.Tee" in name for name in flower_arrangers))
        ground = "https://w3id.org/contrepoint/id/song/blackpink/14492"
        gone = "https://w3id.org/contrepoint/id/song/blackpink/14493"
        ground_lyricists = self.names_for(self.credited(ground, "https://schema.org/lyricist"))
        gone_lyricists = self.names_for(self.credited(gone, "https://schema.org/lyricist"))
        self.assertTrue(any("Amy Allen" in name for name in ground_lyricists))
        self.assertFalse(any("Any Allen" in name for name in ground_lyricists))
        self.assertFalse(any("Amy Allen" in name for name in gone_lyricists))
        self.assertTrue(any("Brian Lee" in name for name in gone_lyricists))
        self.assertFalse(any("Brian Lee" in name for name in ground_lyricists))

    def test_square_one_and_two_keep_track_specific_credits(self) -> None:
        whistle = "https://w3id.org/contrepoint/id/song/blackpink/183"
        boombayah = "https://w3id.org/contrepoint/id/song/blackpink/130"
        fire = "https://w3id.org/contrepoint/id/song/blackpink/254"
        stay = "https://w3id.org/contrepoint/id/song/blackpink/326"
        acoustic = "https://w3id.org/contrepoint/id/song/blackpink/849"
        whistle_lyricists = self.names_for(self.credited(whistle, "https://schema.org/lyricist"))
        boom_lyricists = self.names_for(self.credited(boombayah, "https://schema.org/lyricist"))
        self.assertTrue(any("Bekuh Boom" in name for name in whistle_lyricists))
        self.assertTrue(any("Bekuh Boom" in name for name in boom_lyricists))
        boom_arrangers = self.names_for(self.credited(boombayah, "https://w3id.org/contrepoint/arranger"))
        whistle_arrangers = self.names_for(self.credited(whistle, "https://w3id.org/contrepoint/arranger"))
        self.assertTrue(any("Teddy Park" in name for name in boom_arrangers))
        self.assertFalse(any("Future Bounce" in name or "FUTURE BOUNCE" in name for name in boom_arrangers))
        self.assertTrue(any("Future Bounce" in name or "FUTURE BOUNCE" in name for name in whistle_arrangers))
        fire_arrangers = self.names_for(self.credited(fire, "https://w3id.org/contrepoint/arranger"))
        stay_arrangers = self.names_for(self.credited(stay, "https://w3id.org/contrepoint/arranger"))
        acoustic_lyricists = self.names_for(self.credited(acoustic, "https://schema.org/lyricist"))
        acoustic_arrangers = self.names_for(self.credited(acoustic, "https://w3id.org/contrepoint/arranger"))
        self.assertTrue(any("R.Tee" in name for name in fire_arrangers))
        self.assertFalse(any("R.Tee" in name for name in stay_arrangers))
        self.assertTrue(any("Seo Wonjin" in name or "Seo Won Jin" in name for name in stay_arrangers))
        self.assertTrue(any("Bekuh Boom" in name for name in acoustic_lyricists))
        self.assertTrue(any("Seo Wonjin" in name for name in acoustic_arrangers))
        self.assertFalse(any("Seo Wonjin" in name for name in whistle_arrangers))

    def test_unannotated_fallen_angel_credits_are_not_copied_to_every_song(self) -> None:
        heaven = "https://w3id.org/contrepoint/id/song/blackpink/28039"
        lover = "https://w3id.org/contrepoint/id/song/blackpink/27995"
        angel = "https://w3id.org/contrepoint/id/song/blackpink/28033"
        heaven_lyricists = self.names_for(self.credited(heaven, "https://schema.org/lyricist"))
        lover_lyricists = self.names_for(self.credited(lover, "https://schema.org/lyricist"))
        angel_lyricists = self.names_for(self.credited(angel, "https://schema.org/lyricist"))
        self.assertFalse(any(name == '"Gray"@und' or name.startswith('"Gray"') for name in heaven_lyricists))
        self.assertFalse(any(name == '"Gray"@und' or name.startswith('"Gray"') for name in lover_lyricists))
        self.assertFalse(any(name == '"Spry"@und' or name.startswith('"Spry"') for name in angel_lyricists))
        self.assertTrue(any("Tyler Spry" in name for name in lover_lyricists))
        self.assertFalse(any("Tyler Spry" in name or name == '"Spry"@und' for name in angel_lyricists))
        self.assertFalse(any(name == '"Spry"@und' for name in heaven_lyricists))
        self.assertTrue(any("Tyler Spry" in name for name in heaven_lyricists))

    def test_flower_original_and_instrumental_stay_separate(self) -> None:
        original = "https://w3id.org/contrepoint/id/recording/blackpink/26068"
        instrumental = "https://w3id.org/contrepoint/id/listed-recording/blackpink/26056/1/1"
        flower = "https://w3id.org/contrepoint/id/song/blackpink/26068"
        self.assertNotEqual(original, instrumental)
        self.assertEqual(self.objects(original, "https://schema.org/recordingOf"), {flower})
        self.assertEqual(self.objects(instrumental, "https://schema.org/recordingOf"), {flower})
        self.assertEqual(self.objects(original, "https://schema.org/name"), {'"Flower"@und'})
        self.assertIn('"Flower (Instrumental)"@und', self.objects(instrumental, "https://schema.org/name"))
        self.assertEqual(self.objects(original, "https://schema.org/duration"), {'"PT2M53S"^^xsd:duration'})
        self.assertEqual(self.objects(instrumental, "https://schema.org/duration"), {'"PT2M53S"^^xsd:duration'})

    def test_lange_credits_use_exact_identity_only(self) -> None:
        matched = self.referent("shaniapedia", 'Robert John "Mutt" Lange', "artist", "https://schema.org/Person")
        typo = self.referent("shaniapedia", 'Robert John "Mutt Lange"', "artist", "https://schema.org/Person")
        lane = self.referent("shaniapedia", 'Robert John "Mutt" Lane', "artist", "https://schema.org/Person")
        self.assertEqual(matched, ["https://w3id.org/contrepoint/id/person/shaniapedia/191"])
        self.assertNotEqual(typo, matched)
        self.assertNotEqual(lane, matched)


if __name__ == "__main__":
    unittest.main()
