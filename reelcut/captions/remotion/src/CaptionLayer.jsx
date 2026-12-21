import React from 'react';

/**
 * Unified Caption Layer used by both Web Dashboard Live Preview and Remotion Render.
 * Guarantees that what you see in the Caption Studio is what renders in the video.
 */
export const CaptionLayer = ({
  activeChunk,
  currentTime,
  style,
  canvasWidth = 1080,
  canvasHeight = 1920,
  scale = 1.0,
}) => {
  if (!activeChunk || !activeChunk.words || activeChunk.words.length === 0) {
    return null;
  }

  const s = style || {};
  const font = s.font || 'Montserrat';
  const fontSize = (s.font_size || 88) * scale;
  const color1 = s.color1 || '#FFFFFF';
  const rawHighlight = (s.highlight || 'FFE500').replace(/^#/, '');
  const highlightHex = `#${rawHighlight}`;
  const highlightType = s.highlight_type || 'color';
  const boxColor = s.box_color || '#7c3aed';
  const uppercase = s.uppercase !== false;
  const shadow = s.shadow || 'soft';
  const bgBox = Boolean(s.bg_box);
  const autoRotation = Boolean(s.auto_rotation);
  const alignH = (s.align || 'center').toLowerCase();
  const alignV = (s.valign || s.position || 'bottom').toLowerCase();

  const posX = s.pos_x !== undefined ? Number(s.pos_x) : 50;
  const posY = s.pos_y !== undefined ? Number(s.pos_y) : (alignV === 'top' ? 18 : alignV === 'middle' ? 50 : 70);

  // Active speaking word
  let activeWordIdx = 0;
  activeChunk.words.forEach((w, i) => {
    if (currentTime >= w.start) {
      activeWordIdx = i;
    }
  });

  // Calculate transforms
  const vTransform =
    alignV === 'top' ? '0%' : alignV === 'middle' ? '-50%' : '-100%';

  // Always center horizontal bounding box at posX so left/center/right alignment
  // inside the box never pushes text off-screen.
  const fullTransform = `translate(-50%, ${vTransform}) rotate(${autoRotation ? -2.5 : 0}deg)`;

  const horizontalStyle = {
    left: `${posX}%`,
    width: bgBox ? 'max-content' : '92%',
    maxWidth: '92%',
    textAlign: alignH,
  };

  // Text shadow mapping
  let textShadowVal = undefined;
  if (shadow === 'glow') {
    textShadowVal = `0 0 ${16 * scale}px ${highlightHex}, 0 0 ${24 * scale}px ${highlightHex}`;
  } else if (shadow === 'hard') {
    textShadowVal = `${3 * scale}px ${3 * scale}px ${5 * scale}px #000000`;
  } else if (shadow === 'soft') {
    textShadowVal = `0 ${2 * scale}px ${8 * scale}px rgba(0, 0, 0, 0.75)`;
  }

  const totalChars = activeChunk.words.reduce((sum, w) => sum + (w.text || '').length, 0);
  const isSingleLine = s.lines === 1;
  const autoScale = isSingleLine && totalChars > 12 ? Math.max(0.38, 14 / totalChars) : 1;
  const scaledFontPx = Math.max(12, Math.round(fontSize * autoScale));

  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        pointerEvents: 'none',
        overflow: 'hidden',
        width: '100%',
        height: '100%',
      }}
    >
      <div
        style={{
          position: 'absolute',
          top: `${posY}%`,
          transform: fullTransform,
          transformOrigin: 'center center',
          background: bgBox ? boxColor : undefined,
          padding: bgBox ? `${8 * scale}px ${16 * scale}px` : undefined,
          borderRadius: bgBox ? `${10 * scale}px` : undefined,
          whiteSpace: isSingleLine ? 'nowrap' : 'normal',
          wordBreak: 'normal',
          overflowWrap: 'break-word',
          ...horizontalStyle,
        }}
      >
        <div
          style={{
            fontFamily: `"${font}", "Arial Black", sans-serif`,
            fontSize: `${scaledFontPx}px`,
            fontWeight: 800,
            textTransform: uppercase ? 'uppercase' : 'none',
            lineHeight: 1.18,
            textAlign: alignH,
            textShadow: textShadowVal,
            fontStyle: s.italic ? 'italic' : 'normal',
            // No outline inside a background box (matches the FFmpeg renderer).
            WebkitTextStroke: bgBox ? undefined : `${Math.max(1, Math.round(1.5 * scale))}px rgba(0, 0, 0, 0.85)`,
          }}
        >
          {activeChunk.words.map((w, idx) => {
            const isSpeaking = idx === activeWordIdx;
            const wordText = uppercase ? w.text.toUpperCase() : w.text;
            let wordStyle = {
              color: color1,
              display: 'inline-block',
              transition: 'transform 0.08s ease',
            };

            if (isSpeaking) {
              if (highlightType === 'box') {
                wordStyle = {
                  ...wordStyle,
                  background: boxColor,
                  color: '#FFFFFF',
                  padding: `${2 * scale}px ${8 * scale}px`,
                  borderRadius: `${6 * scale}px`,
                  boxShadow: `0 ${2 * scale}px ${10 * scale}px rgba(0,0,0,0.5)`,
                };
              } else if (highlightType === 'glow') {
                wordStyle = {
                  ...wordStyle,
                  color: highlightHex,
                  textShadow: `0 0 ${16 * scale}px ${highlightHex}, 0 0 ${28 * scale}px ${highlightHex}`,
                };
              } else if (highlightType === 'underline') {
                wordStyle = {
                  ...wordStyle,
                  color: highlightHex,
                  borderBottom: `${4 * scale}px solid ${highlightHex}`,
                  paddingBottom: `${2 * scale}px`,
                };
              } else if (highlightType === 'scale') {
                wordStyle = {
                  ...wordStyle,
                  color: highlightHex,
                  transform: 'scale(1.18)',
                };
              } else if (highlightType === 'none') {
                wordStyle = {
                  ...wordStyle,
                  color: color1,
                };
              } else {
                // Default 'color'
                wordStyle = {
                  ...wordStyle,
                  color: highlightHex,
                };
              }
            }

            return (
              <React.Fragment key={idx}>
                <span style={wordStyle}>
                  {wordText}
                </span>
                {idx < activeChunk.words.length - 1 && (
                  <span
                    aria-hidden="true"
                    style={{
                      display: 'inline-block',
                      width: '0.28em',
                      userSelect: 'none',
                    }}
                  >
                    &nbsp;
                  </span>
                )}
              </React.Fragment>
            );
          })}
        </div>
      </div>
    </div>
  );
};
