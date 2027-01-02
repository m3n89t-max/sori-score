"""Heard notes and visible opening structure jointly constrain a rubato repair."""
import json,sys,tempfile,unittest
from pathlib import Path
from collections import Counter
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from score import Grid
import piano_fidelity as P
from music21 import converter,stream,meter,note,chord,clef


def heard():
    ns = [[t,end,p,0] for t,end in ((0,4),(4,10)) for p in (50,53,57,60)]
    ns += [[t,t+.08,68+i%5,0] for i,t in enumerate(np.arange(1.5,3.2,.08))]
    ns += [[t,t+.3,48,0] for t in np.arange(10,50,2.25)]
    ns += [[t,t+.3,72,0] for t in np.arange(10,50,.75)]
    return ns


def grid():
    g=Grid(np.arange(0,80,.75),0,3);g.compound=True
    g.printed_meter={'signature':'6/8','tracked_subdivision':'eighth','quarter_tempo':80}
    return g


class RubatoTests(unittest.TestCase):
    def test_only_corroborated_opening_resets_first_steady_bar(self):
        g=grid();ns=heard()
        fixed=P.regrid(g,ns,{'opening_bars':2,'transition_seconds':9.5})
        self.assertTrue(fixed.piano_fidelity_v2)
        self.assertAlmostEqual(fixed.place(10),5760)
        self.assertIs(P.regrid(g,ns,{'opening_bars':3,'transition_seconds':9.5}),g)
        self.assertIs(P.regrid(g,[[-1,-.5,72,0]]+ns,{'opening_bars':2,'transition_seconds':9.5}),g)

    def test_separate_attacks_and_held_chord_survive(self):
        ns=heard();g=P.regrid(grid(),ns,{'opening_bars':2,'transition_seconds':9.5})
        ev=P.events(ns,g)
        self.assertEqual(Counter(p for a,b,p,c in ns),Counter(p for t,l,ps in ev for p in ps))
        chord0=next(e for e in ev if e[0]==0)
        self.assertEqual(chord0,(0,2880,[50,53,57,60]))
        left=P.left_hand(ev)
        self.assertTrue(all((0,p) in left for p in (50,53,57,60)))
        attacks=sorted({t for t,l,ps in ev if any(p>=68 for p in ps) and t<2880})
        self.assertEqual(len(attacks),len({a for a,b,p,c in ns if p>=68 and a<4}))

    def test_sustain_chord_label_never_rewrites_pitches(self):
        an={'printed_meter':{'opening_boundaries':[0,4,10]},'piano':[(0,2880,[50,53,57,60]),(2880,2880,[50,53,56,59])],
            'chords':[[0,5760,2,'min','Dm7b5']]}
        old=json.dumps(an['piano']);P.held_chords(an)
        self.assertEqual(json.dumps(an['piano']),old)
        self.assertEqual([c[4] for c in an['chords']],['Dm7','Ddim7'])

    def test_staff_keeps_overlapping_holds(self):
        from music21 import key
        part=P.staff('Piano',[(0,2880,[50,53,57,60]),(1440,480,[48])],clef.BassClef(),'6/8',5760,key.Key('C'))
        s=stream.Score();s.insert(0,part)
        with tempfile.TemporaryDirectory() as tmp:
            f=s.write('musicxml',fp=str(Path(tmp)/'exercise.musicxml'))
            parsed=converter.parse(f).stripTies(inPlace=False)
            notes=[(p.midi,float(n.quarterLength)) for n in parsed.recurse().notes for p in n.pitches]
        self.assertIn((60,3.0),notes)
        self.assertIn((48,.5),notes)
        self.assertEqual(len(notes),5)


if __name__=='__main__':unittest.main()
