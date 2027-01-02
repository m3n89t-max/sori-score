"""Conservative piano timing from a printed opening boundary and heard attacks."""
from __future__ import annotations
from collections import defaultdict
from fractions import Fraction
import numpy as np

TPB = 960


def regrid(grid, notes, evidence):
    """A system change corroborates the end of a stretched, held-chord opening.

    Only use non-overlapping displayed systems, agreeing printed bar counts and
    exactly that many long low-chord attacks. Otherwise retain the existing grid.
    """
    n = int((evidence or {}).get('opening_bars') or 0)
    transition = (evidence or {}).get('transition_seconds')
    if not 1 <= n <= 4 or transition is None:
        return grid
    low = float(np.percentile([x[2] for x in notes], 20))
    groups = []
    for a, b, p, *_ in sorted(notes):
        if p > low or a > transition + 1.25:
            continue
        if groups and abs(a - groups[-1][0]) <= .04:
            groups[-1][1] = max(groups[-1][1], b)
        else:
            groups.append([float(a), float(b)])
    candidates = [a for a, b in groups if transition - .2 <= a <= transition + 1.25]
    if not candidates:
        return grid
    anchor = min(candidates, key=lambda a:abs(a-transition))
    bar_seconds = 3 * grid.period
    heads = [a for a,b in groups if a < anchor - .2 and b-a >= .7 * bar_seconds]
    if len(heads) != n or anchor-heads[0] < 1.15 * n * bar_seconds:
        return grid
    if heads[0] > min(x[0] for x in notes)+.1:
        return grid  # An unsupported pickup must never be dropped.
    boundaries = heads + [anchor]
    if any(b-a < .6 * bar_seconds for a,b in zip(boundaries,boundaries[1:])):
        return grid
    old_index = np.interp(anchor, grid.beats, np.arange(len(grid.beats)))
    post = np.interp(np.arange(old_index, len(grid.beats)-1, 1), np.arange(len(grid.beats)), grid.beats)
    if len(post) < 24:
        return grid
    prefix = [t for a,b in zip(boundaries,boundaries[1:]) for t in np.linspace(a,b,3,endpoint=False)]
    from score import Grid
    result = Grid(np.r_[prefix,post],0,3)
    result.compound = True
    result.piano_fidelity_v2 = True
    result.printed_meter = {**grid.printed_meter, 'opening_boundaries':boundaries,
                            'rubato_tempo_marks':[[i*3,180/(b-a)] for i,(a,b) in enumerate(zip(boundaries,boundaries[1:]))]
                                                + [[n*3,grid.printed_meter['quarter_tempo']]]}
    return result


def events(notes, grid):
    """Keep distinct heard attacks and individual pitch durations, including holds."""
    import subdivide
    notes = [n for n in notes if n[1]>n[0] and 21<=n[2]<=108 and n[3]!=128]
    heaps = subdivide._heaps({float(n[0]) for n in notes})
    positions, last = {}, -10**9
    for heap in heaps:
        # Preserve the attack order even in expressive runs across grid cells.
        t = max(last+60,round(grid.place(heap[0])/60)*60)
        if t < 0:
            continue
        for a in heap:
            positions[a] = t
        last = t
    unique = {}
    for a,b,p,g in notes:
        if a not in positions:
            continue
        t = positions[a]
        end = round(grid.place(b)/60)*60
        unique[t,int(p)] = max(unique.get((t,int(p)),60),max(60,end-t))
    grouped = defaultdict(set)
    for (t,p),length in unique.items():
        grouped[t,length].add(p)
    return [(t,length,sorted(ps)) for (t,length),ps in sorted(grouped.items())]


def left_hand(events):
    import rhythm as R
    _,lh = R.split_hands(events,TPB,melody=set())
    return sorted({(t,p) for t,length,ps in lh for p in ps})


def held_chords(an):
    """Only relabel complete, sustained compact chords; never change any note."""
    import chords as C
    end = (len(an['printed_meter']['opening_boundaries'])-1)*3*TPB
    groups = defaultdict(set)
    for t,length,ps in an['piano']:
        if t < end and length >= TPB:
            groups[t].update(ps)
    names = {(0,3,7,10):'m7',(0,4,7,10):'7',(0,4,7,11):'maj7',(0,3,6,9):'dim7',
             (0,3,7):'m',(0,4,7):''}
    labels = ('C','Db','D','Eb','E','F','Gb','G','Ab','A','Bb','B')
    changed = False
    for t,ps in groups.items():
        ps = sorted(ps)
        if len(ps)<3 or max(ps)>66 or max(ps)-min(ps)>14:
            continue
        shape = tuple(sorted({(p-min(ps))%12 for p in ps}))
        if shape not in names:
            continue
        name = labels[min(ps)%12]+names[shape]
        parsed = C.parse_name(name)
        if not parsed:
            continue
        hi = min(end,(t//(3*TPB)+1)*3*TPB)
        keep = []
        for c in an['chords']:
            a,b = c[0],c[0]+c[1]
            if a<t:keep.append([a,min(b,t)-a]+c[2:])
            if b>hi:keep.append([max(a,hi),b-max(a,hi)]+c[2:])
        root,quality,clean = parsed
        keep.append([t,hi-t,root,quality,clean])
        an['chords'] = sorted(c for c in keep if c[1]>0)
        changed = True
    if changed:
        an.pop('chord_alts',None)  # Splitting segments invalidates the old per-segment alternative indices.


def staff(name, events, clef, ts, end, ks):
    """Allocate overlapping sustained notes to voices instead of shortening them."""
    import copy
    from music21 import stream,instrument,meter,key,note,chord,duration,articulations
    lanes, ends = [], []
    for t,length,ps in sorted(events):
        i = next((i for i,e in enumerate(ends) if e<=t),len(lanes))
        if i==len(lanes):lanes.append([]);ends.append(0)
        lanes[i].append((t,length,ps));ends[i]=t+length
    cooked = []
    for lane in lanes:
        p = stream.Part();p.insert(0,copy.deepcopy(clef))
        for t,sig in ([(0,ts)] if isinstance(ts,str) else ts):p.insert(Fraction(t,TPB),meter.TimeSignature(sig))
        for t,k in (ks if isinstance(ks,list) else [(0,ks)]):
            if k is not None:p.insert(Fraction(t,TPB),key.KeySignature(k.sharps))
        for j,(t,length,ps) in enumerate(lane):
            n = note.Note(ps[0]) if len(ps)==1 else chord.Chord(ps)
            if j+1<len(lane) and length<=TPB//2 and lane[j+1][0]-(t+length)>=60:
                n.articulations.append(articulations.Staccato())
            n.duration = duration.Duration(Fraction(length,TPB));p.insert(Fraction(t,TPB),n)
        finish = max(t+length for t,length,ps in lane)
        if finish<end:p.insert(Fraction(finish,TPB),note.Rest(quarterLength=Fraction(end-finish,TPB)))
        cooked.append(p.makeNotation())
    part = stream.PartStaff(id=name);part.partName=name;part.insert(0,instrument.Piano())
    rows = [list(p.getElementsByClass(stream.Measure)) for p in cooked]
    for b in range(max(map(len,rows),default=0)):
        m = stream.Measure(number=b+1)
        for i,row in enumerate(rows):
            if b>=len(row):continue
            source = row[b]
            if i==0:
                for x in source.getElementsByClass((type(clef),meter.TimeSignature,key.KeySignature)):m.insert(x.offset,copy.deepcopy(x))
            voice = stream.Voice(id=str(i+1))
            first_attack = min((float(n.offset) for n in source.notes),default=float('inf'))
            for original in source.notesAndRests:
                at = original.offset
                n = copy.deepcopy(original)
                if n.isRest:n.style.hideObjectOnPrint=bool(i or at>=first_attack and n.quarterLength<.5)
                voice.insert(at,n)
            m.insert(0,voice)
        part.append(m)
    return part
