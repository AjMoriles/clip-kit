import React from 'react';
import {AbsoluteFill, Composition, interpolate, useCurrentFrame} from 'remotion';

const Hello: React.FC = () => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 20], [0, 1], {extrapolateRight: 'clamp'});
  return (
    <AbsoluteFill style={{background: '#111', justifyContent: 'center', alignItems: 'center'}}>
      <h1 style={{color: 'white', fontSize: 120, fontFamily: 'sans-serif', opacity}}>Remotion OK</h1>
    </AbsoluteFill>
  );
};

export const Root: React.FC = () => (
  <Composition id="Hello" component={Hello} durationInFrames={60} fps={30} width={1280} height={720} />
);
