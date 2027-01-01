"""Regression checks for lost compound meters and pitch changes during rearrangement."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from music21 import chord, meter, note, stream
import analysis as A
import chords as ch
import orchestrate as O
import piano_heard as PH
import rhythm as R
import sheet_import as SI
import video_sheet as VS
import voices as VC


def analysis():
    return {"version": 1, "preserve_heard_pitches": True, "tpb": 960,
            "grid": {"beats": list(range(33)), "origin": 0, "num_beats": 4, "tempo": 60},
            "sources": ["vocals", "guitar", "bass"], "key": [0, "major"],
            "chords": [[0, 7680, 0, "maj"]], "melody": [[0, 240, [61]]],
            "guitar": {"faithful": [[0, 960, [48, 64, 67, 70]]], "easy": [[0, 960, [48, 64, 67, 70]]]},
            "piano": [], "bass": [[0, 240, [37]]], "drums": [], "sung": 1,
            "vocal_stats": {"noise_removed": 0, "octave_slips_fixed": 0}}


class CompoundMeterTests(unittest.TestCase):
    def test_dense_matching_staff_is_not_dropped(self):
        import numpy as np
        image = np.full((220, 500, 3), 255, dtype=np.uint8)
        for y in range(20, 61, 10):
            image[y, 30:471] = 0
        columns = np.linspace(30, 470, 140).astype(int)
        for y in range(120, 161, 10):
            image[y, columns[::2]] = 0
            image[y + 1, columns[1::2]] = 0
        self.assertEqual(len(VS.find_staves(image)), 2)

    def make_sheet(self, directory, signature):
        score = stream.Score()
        part = stream.Part()
        part.partName = "Piano"
        bar = stream.Measure(number=1)
        bar.insert(0, meter.TimeSignature(signature))
        bar.append(chord.Chord([60, 64, 67], quarterLength=3 if signature == "6/8" else 6))
        part.append(bar)
        score.insert(0, part)
        return Path(score.write("musicxml", fp=str(Path(directory) / 'exercise.musicxml')))

    def test_musicxml_keeps_compound_meter_without_changing_event_times(self):
        for signature, beats in (("6/8", 3), ("12/8", 6)):
            with self.subTest(signature=signature), tempfile.TemporaryDirectory() as directory:
                sheet = SI._read_music21(self.make_sheet(directory, signature))
                self.assertEqual(sheet['time_signature'], signature)
                an = SI.build_sheet(sheet, 'exercise')
                self.assertEqual(an['grid']['num_beats'], beats)
                self.assertEqual(R.bars(an).time_signatures(), signature)
                self.assertEqual(max(t + length for part in sheet['parts'] for t, length, _ in part['events']), beats * 960)

    def test_video_join_carries_the_printed_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.make_sheet(directory, '6/8')
            strip = SimpleNamespace(t0=0, t1=3, image=Path(directory)/'unused.png')
            with patch.object(VS, 'octave_shifts', return_value={}):
                sheet = VS.join([strip, strip], [path, path])
            self.assertEqual(sheet['time_signature'], '6/8')
            an = SI.build_sheet(sheet, 'video.webm')
            self.assertEqual(R.bars(an).name, '6/8')

    def test_legacy_three_quarter_analysis_is_unchanged(self):
        an = analysis()
        an['grid']['num_beats'] = 3
        self.assertEqual(R.bars(an).name, '3/4')

    def test_video_retry_only_replaces_a_reading_that_recovers_staves(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            one = self.make_sheet(root, '6/8')
            score = stream.Score()
            for _ in range(2):
                part = stream.Part()
                bar = stream.Measure(number=1)
                bar.insert(0, meter.TimeSignature('6/8'))
                bar.append(note.Note(60, quarterLength=3))
                part.append(bar)
                score.insert(0, part)
            two = Path(score.write('musicxml', fp=str(root/'two.musicxml')))
            image = root/'system.png'
            Image.new('RGB', (200, 100), 'white').save(image)
            strip = SimpleNamespace(image=image, staves=2)
            with patch.object(SI, 'recognize_each', return_value=[two]) as retry:
                self.assertEqual(VS.retry_incomplete([strip], [one], root), [two])
                retry.assert_called_once()
            with patch.object(SI, 'recognize_each', return_value=[one]):
                self.assertEqual(VS.retry_incomplete([strip], [one], root), [one])
            with patch.object(SI, 'recognize_each') as retry:
                self.assertEqual(VS.retry_incomplete([strip], [two], root), [two])
                retry.assert_not_called()
            broken = self.make_sheet(root, '2/4')
            strips = [SimpleNamespace(image=image, staves=2, t0=0, t1=3),
                      SimpleNamespace(image=image, staves=2, t0=3, t1=6)]
            with patch.object(VS, 'octave_shifts', return_value={}):
                joined = VS.join(strips, [two, broken])
            self.assertEqual(joined['time_signature'], '6/8')
            self.assertEqual(joined['info']['unread_systems'], 1)


class FidelityTests(unittest.TestCase):
    def test_opt_in_and_sheet_compatibility(self):
        an = analysis()
        self.assertTrue(A.preserves_heard_pitches(an, 'faithful'))
        self.assertFalse(A.preserves_heard_pitches(an, 'easy'))
        an['origin'] = 'sheet'
        self.assertFalse(A.preserves_heard_pitches(an, 'faithful'))
        an.pop('origin')
        an.pop('preserve_heard_pitches')
        self.assertFalse(A.preserves_heard_pitches(an, 'faithful'))

    def test_bass_keeps_a_heard_chromatic_note(self):
        an = analysis()
        segs, key = A.chord_data(an)
        bass = O.bass_part(an, segs, key.scale, O.CATALOG['piano'], 'faithful', 4)
        self.assertEqual(bass[0][2][0] % 12, 1)
        legacy = copy.deepcopy(an)
        legacy.pop('preserve_heard_pitches')
        with patch.object(ch, 'snap_line', wraps=ch.snap_line) as snap:
            O.bass_part(legacy, segs, key.scale, O.CATALOG['piano'], 'faithful', 4)
            self.assertTrue(snap.called)

    def test_absent_bass_and_auto_guitar_stay_empty_but_explicit_style_works(self):
        an = analysis()
        an['sources'] = ['vocals']
        an['bass'] = []
        an['guitar']['faithful'] = []
        segs, key = A.chord_data(an)
        self.assertEqual(O.bass_part(an, segs, key.scale, O.CATALOG['piano'], 'faithful', 4), [])
        self.assertEqual(O.accomp_part(an, segs, an['melody'], O.CATALOG['guitar'], 'faithful', 4, False), [])
        self.assertTrue(O.accomp_part(an, segs, an['melody'], O.CATALOG['guitar'], 'faithful', 4, False, style='block'))

    def test_piano_arrangement_keeps_the_heard_chord_extension(self):
        an = analysis()
        segs, key = A.chord_data(an)
        name, events = PH.source(an, segs, key.scale)
        self.assertEqual(name, 'guitar')
        self.assertIn(70, {p for _, _, ps in events for p in ps})
        legacy = copy.deepcopy(an)
        legacy.pop('preserve_heard_pitches')
        with patch.object(ch, 'clean_chords', wraps=ch.clean_chords) as clean:
            PH.source(legacy, segs, key.scale)
            self.assertTrue(clean.called)

    def test_faithful_guitar_voices_do_not_fill_from_inferred_chords(self):
        an = analysis()
        segs, _ = A.chord_data(an)
        with patch.object(VC, 'fill_gaps', side_effect=AssertionError('invented notes')), \
                patch.object(VC, 'enrich', side_effect=AssertionError('invented harmony')):
            voices, info = VC.heard_parts(an, 4, 'faithful', segs, 40, 88,
                                         line=[(0, 240, [61])])
        self.assertEqual(info['added'], 0)
        self.assertNotIn('chord_fill', info)
        self.assertNotIn('bass_fill', info)
        heard = {p % 12 for _, _, ps in an['guitar']['faithful'] + an['melody'] + an['bass'] for p in ps}
        self.assertTrue({p % 12 for voice in voices for _, _, ps in voice for p in ps} <= heard)


if __name__ == '__main__':
    unittest.main()
