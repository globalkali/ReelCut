import React, { useEffect, useState } from 'react';
import {
  AbsoluteFill,
  OffthreadVideo,
  continueRender,
  delayRender,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { CaptionLayer } from './CaptionLayer';

// Load the bundled font files for this style before any frame is captured, so the
// render uses the same font as the dashboard preview instead of a system fallback.
// fontFiles: [{family, weight, file}] with `file` relative to the public dir.
const useBundledFonts = (fontFiles) => {
  const [handle] = useState(() =>
    fontFiles && fontFiles.length ? delayRender('Loading caption fonts') : null
  );
  useEffect(() => {
    if (handle === null) return;
    Promise.all(
      fontFiles.map((f) => {
        const face = new FontFace(f.family, `url(${staticFile(f.file)})`, {
          weight: String(f.weight),
        });
        return face.load().then((loaded) => document.fonts.add(loaded));
      })
    )
      .catch((err) => console.error('Caption font failed to load', err))
      .finally(() => continueRender(handle));
  }, [handle, fontFiles]);
};

// chunks: [{start, end, words: [{text, start, end}]}], times in seconds.
export const Captioned = ({ videoFile, chunks, highlight, style, fontFiles }) => {
  useBundledFonts(fontFiles);
  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();
  const t = frame / fps;

  const chunk = chunks.find((c) => t >= c.start && t < c.end);
  const effectiveStyle = {
    highlight: highlight || 'FFE500',
    ...(style || {}),
  };

  return (
    <AbsoluteFill style={{ backgroundColor: 'black' }}>
      {videoFile ? <OffthreadVideo src={staticFile(videoFile)} /> : null}
      <CaptionLayer
        activeChunk={chunk}
        currentTime={t}
        style={effectiveStyle}
        canvasWidth={width}
        canvasHeight={height}
        // font_size is defined in px on the frame's short side (1080 in every
        // orientation), matching the FFmpeg renderer and the dashboard preview.
        scale={Math.min(width, height) / 1080}
      />
    </AbsoluteFill>
  );
};
