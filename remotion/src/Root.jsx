import React from 'react';
import { Composition } from 'remotion';
import { Captioned } from './Captioned';

// Length and frame rate come from the props clipper passes in for each clip.
export const Root = () => (
  <Composition
    id="Captioned"
    component={Captioned}
    width={1080}
    height={1920}
    fps={30}
    durationInFrames={300}
    defaultProps={{
      videoFile: '',
      chunks: [],
      highlight: 'FFE500',
      fontFiles: [],
      durationInSeconds: 10,
      fps: 30,
    }}
    calculateMetadata={({ props }) => ({
      fps: props.fps || 30,
      width: props.width || 1080,
      height: props.height || 1920,
      durationInFrames: Math.max(1, Math.round((props.durationInSeconds || 10) * (props.fps || 30))),
    })}
  />
);
