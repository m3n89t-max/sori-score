"""Source notation must survive a faithful video-score round trip."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from music21 import chord, converter, duration, meter, note, stream, tie
import compound
import pipeline
import sheet_import as SI
import video_sheet as VS
from score import Grid


def fixture(path):
    s = stream.Score()
    for staff in (0, 1):
        p = stream.PartStaff()
        p.partName = 'Piano'
        m = stream.Measure(number=1)
        m.insert(0, meter.TimeSignature('6/8'))
        if staff == 0:
            # Basic tuplet exercise, not a musical work.
            for pitch in (60, 62, 64):
                n = note.Note(pitch)
                n.duration = duration.Duration('eighth')
                n.duration.appendTuplet(duration.Tuplet(3, 2))
                m.append(n)
            n = note.Note(65, quarterLength=2)
            m.append(n)
        else:
            m.append(chord.Chord([48, 55, 60], quarterLength=3))
        p.append(m)
        s.insert(0, p)
    return Path(s.write('musicxml', fp=str(path)))


def signature(xml):
    s = converter.parse(str(xml))
    return [[(float(n.getOffsetInHierarchy(p)), float(n.quarterLength),
              tuple(q.midi for q in n.pitches),
              tuple((t.numberNotesActual, t.numberNotesNormal) for t in n.duration.tuplets))
             for n in p.recurse().notes] for p in s.parts]


class NotationTests(unittest.TestCase):
    def test_piano_midi_has_one_attack_per_event_not_per_barline(self):
        import balance, mido
        events = [(0,4200,[48,55]),(4320,120,[60]),(4440,120,[62])]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'exercise.mid'
            balance.write_piano_events(p,events,82.5)
            attacks = [m.note for tr in mido.MidiFile(p).tracks for m in tr if m.type == 'note_on' and m.velocity]
        self.assertEqual(attacks,[48,55,60,62])

    def test_comparison_frames_ignore_roundoff_at_beat_boundaries(self):
        import score_compare as S
        a = S._frames([(1.0,60,1.0,0)],2.0,.1)
        b = S._frames([(1.0-1e-14,60,1.0,0)],2.0-1e-14,.1)
        np.testing.assert_array_equal(a,b)

    def test_halving_beat_units_preserves_piano_event_timing(self):
        import rhythm as R
        old = {'sources':['piano'],'grid':{'beats':list(range(32)), 'origin':0,'num_beats':3,'tempo':160},
               'melody':[],'bass':[],'piano':[(0,240,[60]),(240,240,[62]),(480,960,[64]),(1440,960,[48,55])],
               'guitar':{'faithful':[],'easy':[]}}
        new = dict(old)
        new['printed_meter'] = {'tracked_subdivision':'eighth'}
        new['grid'] = {**old['grid'],'tempo':80,'compound':True}
        new['piano'] = [(t//2,length//2,ps) for t,length,ps in old['piano']]
        self.assertEqual(R.piano_events(old,'faithful'),
                         [(t*2,length*2,ps) for t,length,ps in R.piano_events(new,'faithful')])

    def test_written_playback_keeps_a_tied_note_duration(self):
        import written
        part = stream.Part()
        for i,kind in enumerate(('start','stop'),1):
            bar = stream.Measure(number=i)
            bar.insert(0,meter.TimeSignature('6/8'))
            n = note.Note(60,quarterLength=3); n.tie = tie.Tie(kind)
            bar.append(n);part.append(bar)
        self.assertEqual(written._events(part,[0,2880],True),[(0,5760,[60])])
        import score_compare
        score = stream.Score();score.insert(0,part)
        from music21 import tempo
        part.getElementsByClass(stream.Measure).first().insert(0,tempo.MetronomeMark(number=60))
        with tempfile.TemporaryDirectory() as tmp:
            p = score.write('musicxml',fp=str(Path(tmp)/'tie.musicxml'))
            events = score_compare.read(p)['notes']
        self.assertEqual(len(events),1)
        self.assertAlmostEqual(events[0][2],6.0)

    def test_video_join_and_faithful_output_keep_tuplets_and_held_chords(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = fixture(root/'input.musicxml')
            st = SimpleNamespace(staves=2, image=root/'unused.png', t0=0, t1=3)
            xml = VS.join_notation([st], [f], root/'joined.musicxml')
            with patch.object(VS, 'octave_shifts', return_value={}):
                sheet = VS.join([st], [f])
            sheet.update(written_xml=xml, written_parts=2)
            an = SI.build_sheet(sheet, 'exercise.webm')
            result = pipeline.arrange(an, root/'result', 'score', 'guitar', 'faithful', 'Exercise')
            self.assertTrue(result['written'])
            self.assertEqual(signature(f), signature(root/'result.musicxml'))
            self.assertEqual(result['time_signature'], '6/8')

    def test_incomplete_system_cannot_disappear_from_notation(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = fixture(Path(tmp)/'input.musicxml')
            self.assertIsNone(VS.join_notation([SimpleNamespace(staves=2)]*2, [f, None], Path(tmp)/'joined.musicxml'))

    def test_meter_requires_agreeing_visual_readings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = fixture(root/'input.musicxml')
            from PIL import Image
            im = root/'strip.png'; Image.new('L', (100,100),255).save(im)
            with patch.object(VS,'extract',return_value=[SimpleNamespace(image=im)]):
                with patch.object(SI,'recognize_each',return_value=[f,f]):
                    self.assertEqual(VS.read_meter('unused.webm',root),'6/8')
                with patch.object(SI,'recognize_each',return_value=[f,None]):
                    self.assertIsNone(VS.read_meter('unused.webm',root))

    def test_printed_meter_reinterprets_subdivision_not_note_times(self):
        g = Grid(np.arange(0, 120, .36), 0, 3)
        # A synthetic low pulse every three tracked eighths.
        ns = [[float(a),float(a+.2),p] for a in np.arange(0,119,1.08) for p in (40,60,64,67)]
        with patch.object(compound,'rolls',side_effect=[(4,12),(5,.2)]):
            new = compound.from_printed(g,ns,'6/8')
        self.assertTrue(new.compound)
        self.assertEqual(new.printed_meter['tracked_subdivision'],'eighth')
        self.assertAlmostEqual(new.period, g.period*2)
        self.assertIs(compound.from_printed(g,ns,'3/4'),g)
        self.assertIs(compound.from_printed(g,ns,None),g)

    def test_legacy_analysis_is_not_opted_into_new_notation_rules(self):
        old = SI.build_sheet({'parts':[{'name':'Piano','events':[(0,2880,[60])],'percussion':False}],
                             'num_beats':3,'tempo':80,'key':None,'chords':[]},'old')
        self.assertNotIn('preserve_written_notation', old)

    def test_benchmark_distinguishes_three_quarter_from_six_eight(self):
        import bench
        an = {'grid':{'num_beats':3}}
        self.assertEqual(bench.score_all({'time_signature':'6/8'},an)['박자표 표기'],0)
        an['grid']['compound'] = True
        self.assertEqual(bench.score_all({'time_signature':'6/8'},an)['박자표 표기'],100)


if __name__ == '__main__':
    unittest.main()
