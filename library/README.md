# Your media library

Your own music and sound effects live here. Git ignores everything in this folder
except this file, so nothing you add is ever published.

```
library/
├── music/          background music tracks
└── sfx/            sound effects, one folder per category
    ├── whoosh/     zoom-ins and transitions
    ├── pop/        light accents on emphasis moments
    ├── impact/     punches, hits, bass drops
    ├── reveal/     ta-da, magic, correct answer
    ├── reaction/   meme reactions: ba-dum-tss, crickets, air horn...
    ├── tension/    suspense, heartbeat, risers
    └── ui/         camera shutter, cash register, typewriter, bleep
```

## Music

Put `.mp3`, `.wav`, `.m4a`, `.aac`, `.ogg`, `.flac` or `.opus` files in `music/`. They appear
in the "Background music" list when you add a video and in each clip's audio settings.
"Auto" gives each clip a different track. Music is mixed quietly and drops further while
someone is talking.

## Sound effects

Drop audio files into a category folder and they are used automatically; no code change
is needed. Each clip picks one sound per category and keeps it, so a clip sounds
consistent. Levels are matched automatically, so files can be any loudness.

When a category is empty, ReelCut falls back to its two built-in sounds in
`reelcut/assets/sfx/` (a whoosh and a pop, generated with FFmpeg).

Use a different folder with the `REELCUT_MUSIC_DIR` and `REELCUT_SFX_DIR` environment
variables.

Only use music and sounds you have the rights to post.
