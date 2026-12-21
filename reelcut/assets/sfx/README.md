# Built-in sound effects

The fallback sounds used when `library/sfx/` has nothing in a category. Both are generated
with FFmpeg (no third-party recordings, nothing to license):

```sh
ffmpeg -f lavfi -i "anoisesrc=color=pink:duration=0.5:amplitude=0.9:seed=7" \
  -af "highpass=f=350,lowpass=f=5000,afade=t=in:d=0.32:curve=exp,afade=t=out:st=0.32:d=0.18:curve=exp,aformat=channel_layouts=stereo,aresample=48000" whoosh.wav
ffmpeg -f lavfi -i "aevalsrc='0.8*sin(2*PI*t*(1100-3000*t))*exp(-t*38)':d=0.14:s=48000" \
  -af "afade=t=in:d=0.004,aformat=channel_layouts=stereo" pop.wav
```

- `whoosh.wav` (category `whoosh`) plays as a punch-in zoom starts.
- `pop.wav` (category `pop`) marks an emphasis moment when punch-in zooms are off.

To add more sounds, put them in `library/sfx/<category>/` instead of here.
