"""Rebuild the original music and game cues with Python + NumPy. No external samples."""
from pathlib import Path
from functools import lru_cache
import wave
import numpy as np

ROOT = Path(__file__).resolve().parent / "music"
SR = 22050
TAU = np.pi * 2


def time(sec):
    return np.arange(round(sec * SR)) / SR


def gate(t, attack=.006, release=.025):
    def ramp(x):
        return np.sin(np.clip(x, 0, 1) * np.pi/2)**2
    return ramp(t / attack) * ramp((t[-1]-t) / release)


def osc(hz):
    return np.sin(TAU / SR * np.cumsum(hz))


def noise(t, hz, seed):
    rng = np.random.default_rng(seed)
    n = rng.standard_normal(len(t))
    f = np.fft.rfftfreq(len(n), 1/SR)
    band = np.exp(-.5 * (np.log((f+1)/hz)/.48)**2)
    x = np.fft.irfft(np.fft.rfft(n)*band, n=len(n))
    return x / x.std()


def write(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    assert np.isfinite(x).all() and abs(x).max() < .96
    with wave.open(str(path), "wb") as w:
        w.setparams((1 if x.ndim==1 else 2, 2, SR, 0, 'NONE',''))
        w.writeframes((x*32767).round().astype('<i2').tobytes())


def effects():
    # Frequency sweeps integrate instantaneous pitch, so no abrupt phase jumps.
    def tap(start, end, duration, decay, attack=.005, texture=.0):
        t = time(duration)
        f = end + (start-end)*np.exp(-5*t/duration)
        tone = osc(f) + .13*osc(2.01*f) + .045*osc(3.02*f)
        return (tone + texture*noise(t,720,19))*gate(t,attack,.022)*np.exp(-decay*t)

    def air(hz, duration, decay):
        t = time(duration)
        return noise(t,hz,31)*gate(t,.009,.038)*np.exp(-decay*t)

    def mix(*parts):
        out = np.zeros(max(round(at*SR)+len(data) for at,data in parts))
        for at,data in parts:
            i=round(at*SR)
            out[i:i+len(data)] += data
        return out

    def chord(notes, delay, length=.34):
        return mix(*[(i*delay, tap(f*1.003,f,length,9,.009)*(.94**i))
                     for i,f in enumerate(notes)])

    cues = {
        'select': (.052, tap(395,243,.095,31,.007,.024)),
        'jump': (.105, mix((0,tap(160,455,.19,11,.012)),(.018,.09*air(920,.19,10)))),
        'coin': (.084, chord([523,784],.052,.23)),
        'hit': (.155, mix((0,tap(164,61,.26,12,.003)),(0,.29*air(460,.19,14)))),
        'stomp': (.138, mix((0,tap(220,74,.15,18)),(.018,.12*air(330,.12,16)))),
        'hook': (.124, mix((0,.38*air(830,.25,7)),(.03,tap(405,138,.18,12)),
                           (.14,.55*tap(470,400,.14,24)))),
        'boom': (.21, mix((0,tap(144,48,.57,6,.004)),(.014,.34*air(190,.58,6)),
                           (.054,.17*air(620,.3,12)))),
        'magic': (.102, mix((0,chord([294,440,587],.056)),(.04,.18*air(1380,.4,6)))),
        'win': (.132, chord([261.63,329.63,392,523.25,659.26,784],.115,.57)),
        'bump': (.105, tap(184,101,.115,23,.004,.09)),
        'shard': (.107, chord([330,494,659,740,988],.068,.39)),
        'oneup': (.118, chord([392,494,587,784,659,988],.086,.42)),
        'buy': (.092, chord([349,523,698],.061,.27)),
        'nope': (.082, mix((0,tap(235,196,.13,14)),(.092,.86*tap(196,147,.18,15))))
    }
    for name,(peak,data) in cues.items():
        write(ROOT/'sfx'/(name+'.wav'), data*peak/abs(data).max())


def hz(n):
    return 440 * 2**((n-69)/12)


@lru_cache(None)
def cowbell(note):
    t = time(.45)
    f = hz(note)
    # Detuned resonators and a brief pitch bend give the Memphis bell its attack.
    bend = f*(1+.036*np.exp(-65*t))
    x = osc(bend) + .67*osc(1.487*bend) + .23*osc(2.708*bend)*np.exp(-23*t)
    return np.tanh(x*1.48)*gate(t,.004)*np.exp(-10*t)


def drums():
    t=time(.38)
    kick = np.tanh(1.65*osc(48+136*np.exp(-36*t))) * np.exp(-10*t)*gate(t,.002)
    kick += noise(t,1180,11)*.15*np.exp(-72*t)*gate(t,.001)
    env = sum(np.exp(-40*np.maximum(t-at,0))*(t>=at) for at in (0,.011,.022))
    clap = (noise(t,1450,20)*env*.31+noise(t,2100,21)*np.exp(-13*t)*.26+
            osc(174+61*np.exp(-45*t))*np.exp(-23*t)*.52)*gate(t,.002)
    hat = noise(t,5050,22)*gate(t,.002)
    return kick,clap,hat*np.exp(-71*t),hat*np.exp(-17*t)


def track(name,bpm,root,changes,hooks):
    step=SR*60/bpm/4
    bars=24
    length=round(step*16*bars)
    rhythm=np.zeros((length,2))
    tune=np.zeros_like(rhythm)
    duck=np.ones(length)
    kick,clap,hat,openhat=drums()
    soft=name=='map'
    hard=name=='boss'

    def add(bus,pos,x,gain,pan=0):
        start=round(pos*step)%length
        data=x[:,None]*np.array([1-pan,1+pan])*gain
        count=min(len(data),length-start)
        bus[start:start+count]+=data[:count]
        if count<len(data):
            bus[:len(data)-count]+=data[count:]

    for b in range(bars):
        start=b*16
        base=root+changes[b%4]
        sparse=8<=b<12 or (soft and b<4)
        fill=b%8==7
        # A filtered half-time breakdown gives the repeated hook some space.
        for j,interval in enumerate((12,19,24+(3 if changes[b%4]==0 else 0))):
            t=time(19*step/SR)
            f=hz(base+interval)
            pad=(np.sin(TAU*f*t)+.64*np.sin(TAU*f*1.004*t))*gate(t,.24,.49)
            add(tune,start-.5,pad,.055 if soft or sparse else .034,(-.32,.32,-.13)[j])

        pattern=hooks[(b%4 + (1 if b>=16 else 0))%len(hooks)]
        for idx,(p,n) in enumerate(pattern):
            if sparse and idx%2: continue
            if fill and p>=13: continue
            note=root+36+n
            pos=start+p+(.065 if p%2 else 0)
            gain=(.145 if soft else .191)*(.82 if idx%2 else 1)
            sound=cowbell(note)
            add(tune,pos,sound,gain)
            add(tune,pos+3,sound,.24*gain,-.62)
            add(tune,pos+6,sound,.115*gain,.64)
            if b>=16 and idx%3==0:
                add(tune,pos,cowbell(note-12),.087,.13)
        if fill:
            for j,n in enumerate((7,3,1)):
                add(tune,start+13+j,cowbell(root+36+n),.11+.015*j)

        kicks=([0,6,10] if soft else [0,6,9,14] if b%2==0 else [0,3,7,10,12])
        if hard: kicks=[0,4,8,12] if b%2==0 else [0,4,7,10,12,15]
        if sparse: kicks=[0,10] if b%2==0 else [0,7]
        if fill: kicks=[p for p in kicks if p<12]
        for p in kicks:
            add(rhythm,start+p,kick,.65 if soft else .82)
            at=round((start+p)*step)
            curve=1-.71*np.exp(-time(.26)*13)
            # Start the sidechain dip just before each kick, including beat one.
            lead=round(.009*SR)
            before=(at+np.arange(-lead,0)) % length
            duck[before]=np.minimum(duck[before],np.linspace(1,curve[0],lead))
            segment=duck[at:at+len(curve)]
            np.minimum(segment,curve[:len(segment)],out=segment)
        # 808 glides into the next root. Leave room around the kick.
        bass_hits=[0,6,10] if not sparse else [0,9]
        if b%2 and not sparse: bass_hits=[0,3,8,12]
        for j,p in enumerate(bass_hits):
            end=(bass_hits+[16])[j+1]
            if fill and p>=12: continue
            t=time((end-p-.12)*step/SR)
            f=hz(base+(12 if j==1 and b%2 else 0))
            pitch=f*(1+.26*np.exp(-42*t))
            if end==16 and b%2:
                pitch+=(hz(root+changes[(b+1)%4])-f)*np.clip(1-(t[-1]-t)/.155,0,1)**2
            sub=osc(pitch)+.26*osc(2*pitch)+.1*osc(3*pitch)
            add(tune,start+p,np.tanh(sub*(1.55 if soft else 2.45))*gate(t,.009,.05)*np.exp(-.85*t),.41)
        for p in ([8] if sparse else [4,12]):
            add(rhythm,start+p+.04,clap,.25 if soft else .33)
        for j in range(8):
            if sparse and j%2: continue
            add(rhythm,start+2*j+.07*(j%2),hat,.048 if j%2 else .033,.22*(-1)**j)
        if not sparse:
            add(rhythm,start+6,openhat,.039,.2)
            if b%2:
                for k in range(3): add(rhythm,start+14+k*2/3,hat,.047-.006*k,-.22)
        if fill:
            for k in range(4): add(rhythm,start+14+k*.5,clap,.052+.021*k)
    x=rhythm+tune*duck[:,None]
    x=np.tanh(x*1.27)
    # Circular smoothing keeps the loop boundary continuous.
    x=.56*x+.22*(np.roll(x,1,axis=0)+np.roll(x,-1,axis=0))
    x-=x.mean(axis=0)
    target=.16 if soft else .187
    x*=min(target/np.sqrt(np.mean(x*x)),.76/np.max(abs(x)))
    write(ROOT/(name+'.wav'),x)


if __name__=='__main__':
    effects()
    track('map',94,29,[0,-2,-4,-2],[
        [(0,7),(3,3),(6,0),(10,7),(14,10)],
        [(0,5),(4,3),(7,1),(12,0)],
        [(0,3),(3,7),(6,8),(10,7),(13,3)],
        [(0,5),(6,1),(10,0),(14,-2)]])
    track('level',124,30,[0,0,-2,1],[
        [(0,0),(3,3),(6,7),(8,0),(10,8),(13,7),(15,3)],
        [(0,0),(2,0),(5,3),(7,1),(10,0),(12,-2),(14,0)],
        [(0,10),(3,7),(6,3),(8,5),(11,3),(14,1)],
        [(0,1),(3,5),(6,8),(9,7),(12,3),(15,1)]])
    track('boss',146,28,[0,1,0,-2],[
        [(0,0),(2,7),(4,0),(7,1),(8,0),(11,7),(13,12),(15,7)],
        [(0,1),(2,1),(5,8),(7,5),(9,1),(12,8),(14,7)],
        [(0,12),(3,7),(6,3),(8,0),(10,7),(13,3),(14,1)],
        [(0,-2),(3,5),(6,3),(7,1),(10,0),(12,-2),(14,1)]])

