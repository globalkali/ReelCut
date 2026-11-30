import React, { useEffect, useState } from 'react';
import {
  Bookmark,
  ChevronDown,
  ChevronUp,
  Crown,
  Sliders,
  Sparkles,
} from 'lucide-react';
import { PRESETS, type CaptionPreset } from '../captionPresets';
import type { CaptionStyle } from '../types';

export const FONTS = [
  'Montserrat',
  'Roboto',
  'Roboto Mono',
  'Lato',
  'Raleway',
  'Oswald',
  'Merriweather',
  'Poppins',
  'Inter',
  'Nunito Sans',
  'Open Sans',
  'PT Sans',
  'Noto Sans',
  'Imperial Script',
  'Archivo',
  'Bebas Neue',
  'Komika Axis',
  'Rockstar',
  'Impact',
  'Akira',
  'Concert One',
  'Charm',
  'Barlow Condensed',
  'Barlow Semi Condensed',
  'Josefin Sans',
  'Atkinson Hyperlegible Mono',
  'Arimo',
  'Fredoka',
  'Dancing Script',
  'Great Vibes',
  'Alex Brush',
  'Sriracha',
  'Chango',
  'Caveat Brush',
  'Akaya Kanadaka',
  'Courgette',
  'Chewy',
  'Poetsen One',
  'Titan One',
  'Salsa',
  'Alkatra',
];

interface StepperInputProps {
  value: number;
  min: number;
  max: number;
  step?: number;
  onChange: (val: number) => void;
}

function StepperInput({ value, min, max, step = 1, onChange }: StepperInputProps) {
  return (
    <div className="stepper-box">
      <input
        type="text"
        inputMode="numeric"
        value={value}
        onChange={(e) => {
          const v = parseInt(e.target.value, 10);
          if (!isNaN(v)) {
            onChange(Math.max(min, Math.min(max, v)));
          }
        }}
        className="stepper-input-val"
      />
      <div className="stepper-arrows">
        <button
          type="button"
          tabIndex={-1}
          className="stepper-arrow-btn"
          onClick={() => onChange(Math.min(max, (value || min) + step))}
          aria-label="Increase"
        >
          <ChevronUp size={11} strokeWidth={2.5} />
        </button>
        <button
          type="button"
          tabIndex={-1}
          className="stepper-arrow-btn"
          onClick={() => onChange(Math.max(min, (value || min) - step))}
          aria-label="Decrease"
        >
          <ChevronDown size={11} strokeWidth={2.5} />
        </button>
      </div>
    </div>
  );
}

interface CaptionStudioProps {
  style: CaptionStyle;
  onChange: (newStyle: CaptionStyle) => void;
  onApplyToAll?: (newStyle: CaptionStyle) => void;
}

export function CaptionStudio({ style, onChange, onApplyToAll }: CaptionStudioProps) {
  const [category, setCategory] = useState<'dynamic' | 'basic' | 'word' | 'custom'>('dynamic');
  const [customPresets, setCustomPresets] = useState<CaptionPreset[]>([]);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [presetSavedName, setPresetSavedName] = useState('');
  const [showSaveModal, setShowSaveModal] = useState(false);

  // Load custom presets from localStorage on mount
  useEffect(() => {
    try {
      const saved = localStorage.getItem('clipper_custom_caption_presets');
      if (saved) {
        setCustomPresets(JSON.parse(saved));
      }
    } catch {
      // ignore parse errors
    }
  }, []);

  const saveCustomPreset = () => {
    const name = presetSavedName.trim() || `Custom Style ${customPresets.length + 1}`;
    const newPreset: CaptionPreset = {
      id: `custom-${Date.now()}`,
      name,
      category: 'custom',
      font: style.font || 'Montserrat',
      color1: style.color1 || '#FFFFFF',
      highlight: style.highlight || 'FFE500',
      font_size: style.font_size || 88,
      highlight_type: style.highlight_type || 'color',
      box_color: style.box_color,
      uppercase: style.uppercase ?? true,
      shadow: style.shadow || 'hard',
      bg_box: style.bg_box,
      words_per_caption: style.words_per_caption || 3,
      lines: [
        { text: 'THE QUICK', color: '#FFFFFF', font: style.font || 'Montserrat', uppercase: true },
        { text: 'BROWN', color: `#${style.highlight || 'FFE500'}`, font: style.font || 'Montserrat', uppercase: true },
      ],
    };
    const updated = [newPreset, ...customPresets];
    setCustomPresets(updated);
    try {
      localStorage.setItem('clipper_custom_caption_presets', JSON.stringify(updated));
    } catch {
      // ignore
    }
    setPresetSavedName('');
    setShowSaveModal(false);
    setCategory('custom');
  };

  const currentPresets = category === 'custom' ? customPresets : PRESETS.filter((p) => p.category === category);

  const applyPreset = (p: CaptionPreset) => {
    onChange({
      ...style,
      name: p.name,
      font: p.font,
      color1: p.color1,
      highlight: p.highlight.replace('#', ''),
      font_size: p.font_size,
      highlight_type: p.highlight_type,
      box_color: p.box_color,
      uppercase: p.uppercase,
      shadow: p.shadow,
      bg_box: p.bg_box,
      words_per_caption: p.words_per_caption,
    });
  };

  return (
    <div className="caption-studio-container" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {/* Sub-category tabs matching Image 2 */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: '1px solid var(--border)',
          paddingBottom: 4,
        }}
      >
        <div className="caption-subtabs">
          {(
            [
              ['my_captions', `My Captions (${customPresets.length})`],
              ['basic', 'Basic'],
              ['dynamic', 'Dynamic'],
              ['word', 'Word'],
            ] as const
          ).map(([key, label]) => {
            const catKey = key === 'my_captions' ? 'custom' : key;
            const isActive = category === catKey;
            return (
              <button
                key={key}
                type="button"
                className={`caption-subtab-btn ${isActive ? 'active' : ''}`}
                onClick={() => setCategory(catKey)}
              >
                {label}
              </button>
            );
          })}
        </div>

        <button
          type="button"
          className="btn btn-sm"
          style={{ fontSize: 11, padding: '4px 10px' }}
          onClick={() => setShowSaveModal(true)}
        >
          <Bookmark size={12} /> Save Look
        </button>
      </div>

      {/* Preset Grid Matching Image 2 (6 Columns) */}
      {currentPresets.length === 0 && category === 'custom' ? (
        <div style={{ padding: 24, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13, background: 'var(--surface-2)', borderRadius: 8 }}>
          No saved custom captions yet. Customize below and click "Save Look" to create your first preset!
        </div>
      ) : (
        <div
          className="caption-preset-grid"
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(6, 1fr)',
            gap: 8,
            maxHeight: 380,
            overflowY: 'auto',
            paddingRight: 4,
          }}
        >
          {currentPresets.map((p) => {
            const isSelected =
              style.font === p.font &&
              style.highlight?.toUpperCase() === p.highlight.replace('#', '').toUpperCase() &&
              style.highlight_type === p.highlight_type &&
              Boolean(style.bg_box) === Boolean(p.bg_box);

            return (
              <div
                key={p.id}
                onClick={() => applyPreset(p)}
                style={{
                  position: 'relative',
                  background: '#161920',
                  border: isSelected ? '2px solid #5b7fff' : '1px solid rgba(255, 255, 255, 0.08)',
                  boxShadow: isSelected ? '0 0 12px rgba(91, 127, 255, 0.4)' : undefined,
                  borderRadius: 8,
                  minHeight: 72,
                  padding: '6px 4px',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  cursor: 'pointer',
                  overflow: 'hidden',
                  userSelect: 'none',
                  transition: 'all 0.12s ease',
                }}
              >
                {/* Crown badge for featured presets matching Image 2 */}
                {p.featured && (
                  <Crown
                    size={10}
                    style={{
                      position: 'absolute',
                      top: 4,
                      right: 4,
                      color: '#f59e0b',
                      opacity: 0.9,
                    }}
                  />
                )}

                {/* Preset Preview Typography Box */}
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    width: '100%',
                    height: '100%',
                    textAlign: 'center',
                    pointerEvents: 'none',
                  }}
                >
                  {p.badgeContainer ? (
                    <div
                      style={{
                        background: p.badgeContainer.bg || 'transparent',
                        border: p.badgeContainer.border || 'none',
                        padding: p.badgeContainer.padding || '2px 6px',
                        borderRadius: p.badgeContainer.borderRadius ?? 4,
                        display: 'inline-flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        justifyContent: 'center',
                      }}
                    >
                      {p.lines?.map((line, lIdx) => (
                        <span
                          key={lIdx}
                          style={{
                            fontFamily: `"${line.font || p.font}", sans-serif`,
                            color: line.color || p.color1 || '#FFFFFF',
                            fontSize: line.fontSize || 10,
                            fontWeight: 700,
                            textTransform: line.uppercase || p.uppercase ? 'uppercase' : 'none',
                            fontStyle: line.italic || p.italic ? 'italic' : 'normal',
                            lineHeight: 1.2,
                            whiteSpace: 'nowrap',
                          }}
                        >
                          {line.text}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1 }}>
                      {p.lines?.map((line, lIdx) => (
                        <div
                          key={lIdx}
                          style={{
                            fontFamily: `"${line.font || p.font}", sans-serif`,
                            color: line.color || p.color1 || '#FFFFFF',
                            fontSize: line.fontSize || (p.lines && p.lines.length > 2 ? 10 : 12),
                            fontWeight: 700,
                            textTransform: line.uppercase || p.uppercase ? 'uppercase' : 'none',
                            fontStyle: line.italic || p.italic ? 'italic' : 'normal',
                            lineHeight: 1.18,
                            whiteSpace: 'nowrap',
                            background: line.bg || undefined,
                            padding: line.bg ? '1px 6px' : undefined,
                            borderRadius: line.bg ? 10 : undefined,
                            textShadow:
                              line.glow
                                ? `0 0 10px ${line.glow}, 0 0 16px ${line.glow}`
                                : p.shadow === 'glow'
                                ? `0 0 10px #${p.highlight}`
                                : p.shadow === 'hard'
                                ? '1px 1px 2px #000'
                                : undefined,
                          }}
                        >
                          {line.text}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* EDIT CAPTION CONTROLS */}
      <div
        style={{
          background: 'var(--surface)',
          border: '1px solid var(--border)',
          borderRadius: 8,
          padding: 14,
          display: 'flex',
          flexDirection: 'column',
          gap: 14,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600, fontSize: 13 }}>
            <Sliders size={14} style={{ color: 'var(--accent)' }} /> Edit Caption Style
          </div>
          <button
            type="button"
            className="btn btn-sm btn-icon"
            onClick={() => setShowAdvanced((v) => !v)}
            title="Toggle advanced controls"
          >
            {showAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
        </div>

        {/* Primary Controls: Font & Highlight Style */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <div>
            <label className="field-label" style={{ fontSize: 11, marginBottom: 4 }}>
              Font Family
            </label>
            <select
              className="select"
              value={style.font || 'Montserrat'}
              onChange={(e) => onChange({ ...style, font: e.target.value })}
              style={{ fontSize: 12 }}
            >
              {FONTS.map((f) => (
                <option key={f} value={f} style={{ fontFamily: `"${f}", sans-serif` }}>
                  {f}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="field-label" style={{ fontSize: 11, marginBottom: 4 }}>
              Highlight Style
            </label>
            <select
              className="select"
              value={style.highlight_type || 'color'}
              onChange={(e) =>
                onChange({
                  ...style,
                  highlight_type: e.target.value as CaptionStyle['highlight_type'],
                })
              }
              style={{ fontSize: 12 }}
            >
              <option value="color">Colored Word</option>
              <option value="box">Pill Box</option>
              <option value="glow">Neon Glow</option>
              <option value="underline">Underline</option>
              <option value="scale">Scale Up</option>
              <option value="none">Plain</option>
            </select>
          </div>
        </div>

        {/* Colors Row */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <div>
            <label className="field-label" style={{ fontSize: 11, marginBottom: 4 }}>
              Color 1 (Main text)
            </label>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <input
                type="color"
                value={style.color1 || '#FFFFFF'}
                onChange={(e) => onChange({ ...style, color1: e.target.value })}
                style={{ width: 32, height: 32, border: 'none', background: 'none', cursor: 'pointer' }}
              />
              <input
                type="text"
                className="input mono"
                value={style.color1 || '#FFFFFF'}
                onChange={(e) => onChange({ ...style, color1: e.target.value })}
                style={{ fontSize: 12, padding: '4px 8px' }}
              />
            </div>
          </div>

          <div>
            <label className="field-label" style={{ fontSize: 11, marginBottom: 4 }}>
              Color 2 (Highlight)
            </label>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <input
                type="color"
                value={`#${style.highlight || 'FFE500'}`}
                onChange={(e) => onChange({ ...style, highlight: e.target.value.replace('#', '') })}
                style={{ width: 32, height: 32, border: 'none', background: 'none', cursor: 'pointer' }}
              />
              <input
                type="text"
                className="input mono"
                value={`#${style.highlight || 'FFE500'}`}
                onChange={(e) => onChange({ ...style, highlight: e.target.value.replace('#', '') })}
                style={{ fontSize: 12, padding: '4px 8px' }}
              />
            </div>
          </div>
        </div>

        {/* Text Size Slider */}
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }}>
            <span className="field-label">Text Size</span>
            <span className="mono">{style.font_size || 88}px</span>
          </div>
          <input
            type="range"
            min={60}
            max={120}
            step={2}
            value={style.font_size || 88}
            onChange={(e) => onChange({ ...style, font_size: Number(e.target.value) })}
            style={{ width: '100%', accentColor: 'var(--accent)' }}
          />
        </div>

        {/* Alignment, Position, Lines, Characters & Auto Rotation Controls Matching Reference Image 3 */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
          {/* 1. Alignment (Horizontal & Vertical segmented buttons side by side) */}
          <div className="caption-control-row">
            <span className="caption-control-label">Alignment</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              {/* Horizontal Group: Left, Center, Right */}
              <div className="segmented-group">
                <button
                  type="button"
                  className={`segmented-btn ${style.align === 'left' ? 'active' : ''}`}
                  title="Align Left"
                  onClick={() => onChange({ ...style, align: 'left' })}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                    <path d="M2 2v12M6 5h8M6 11h6" />
                  </svg>
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${(style.align || 'center') === 'center' ? 'active' : ''}`}
                  title="Align Center"
                  onClick={() => onChange({ ...style, align: 'center' })}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                    <path d="M8 2v12M3 5h10M4 11h8" />
                  </svg>
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${style.align === 'right' ? 'active' : ''}`}
                  title="Align Right"
                  onClick={() => onChange({ ...style, align: 'right' })}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                    <path d="M14 2v12M2 5h8M4 11h6" />
                  </svg>
                </button>
              </div>

              {/* Vertical Group: Top, Middle, Bottom */}
              <div className="segmented-group">
                <button
                  type="button"
                  className={`segmented-btn ${style.valign === 'top' || style.position === 'top' ? 'active' : ''}`}
                  title="Align Top"
                  onClick={() => onChange({ ...style, valign: 'top', position: 'top', pos_y: 18 })}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                    <path d="M2 2h12M5 6v8M11 6v6" />
                  </svg>
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${style.valign === 'middle' || style.position === 'middle' ? 'active' : ''}`}
                  title="Align Middle"
                  onClick={() => onChange({ ...style, valign: 'middle', position: 'middle', pos_y: 50 })}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                    <path d="M2 8h12M5 3v10M11 4v8" />
                  </svg>
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${(style.valign || style.position || 'bottom') === 'bottom' ? 'active' : ''}`}
                  title="Align Bottom"
                  onClick={() => onChange({ ...style, valign: 'bottom', position: 'bottom', pos_y: 70 })}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                    <path d="M2 14h12M5 2v8M11 4v6" />
                  </svg>
                </button>
              </div>
            </div>
          </div>

          {/* 2. Position (X and Y percentage inputs) */}
          <div className="caption-control-row">
            <span className="caption-control-label">Position</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <div className="pos-input-wrap">
                <span className="pos-input-prefix">X</span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={style.pos_x ?? 50}
                  onChange={(e) => {
                    const val = Math.max(0, Math.min(100, Number(e.target.value) || 0));
                    onChange({ ...style, pos_x: val });
                  }}
                  className="pos-input"
                />
              </div>
              <div className="pos-input-wrap">
                <span className="pos-input-prefix">Y</span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={style.pos_y ?? (style.position === 'top' ? 18 : style.position === 'middle' ? 50 : 70)}
                  onChange={(e) => {
                    const val = Math.max(0, Math.min(100, Number(e.target.value) || 0));
                    const pos = val < 33 ? 'top' : val < 66 ? 'middle' : 'bottom';
                    onChange({ ...style, pos_y: val, position: pos, valign: pos });
                  }}
                  className="pos-input"
                />
              </div>
            </div>
          </div>

          {/* 3. Lines (stepper input with up/down chevrons) */}
          <div className="caption-control-row">
            <span className="caption-control-label">Lines</span>
            <StepperInput
              min={1}
              max={3}
              value={style.lines ?? 1}
              onChange={(lines) => onChange({ ...style, lines })}
            />
          </div>

          {/* 4. Characters (stepper input with up/down chevrons) */}
          <div className="caption-control-row">
            <span className="caption-control-label">Characters</span>
            <StepperInput
              min={4}
              max={60}
              value={style.characters ?? 10}
              onChange={(characters) => onChange({ ...style, characters })}
            />
          </div>

          {/* 5. Auto Rotation (toggle switch) */}
          <div className="caption-control-row">
            <span className="caption-control-label">Auto Rotation</span>
            <button
              type="button"
              className={`toggle-switch ${style.auto_rotation ? 'active' : ''}`}
              onClick={() => onChange({ ...style, auto_rotation: !style.auto_rotation })}
              aria-label="Toggle Auto Rotation"
            >
              <span className="toggle-thumb" />
            </button>
          </div>

          {/* 6. Formatting Toggles */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, paddingTop: 6 }}>
            <label className="checkbox-row" style={{ fontSize: 12 }}>
              <input
                type="checkbox"
                checked={style.uppercase ?? true}
                onChange={(e) => onChange({ ...style, uppercase: e.target.checked })}
              />
              <span>ALL CAPS (UPPERCASE)</span>
            </label>

            <label className="checkbox-row" style={{ fontSize: 12 }}>
              <input
                type="checkbox"
                checked={Boolean(style.bg_box)}
                onChange={(e) => onChange({ ...style, bg_box: e.target.checked })}
              />
              <span>Dark Line Box</span>
            </label>
          </div>
        </div>

        {/* Apply to All Clips button */}
        {onApplyToAll && (
          <div style={{ paddingTop: 8, borderTop: '1px solid var(--border)' }}>
            <button
              type="button"
              className="btn btn-sm"
              style={{ width: '100%', justifyContent: 'center' }}
              onClick={() => onApplyToAll(style)}
              title="Apply this caption look to every clip in the current project"
            >
              <Sparkles size={13} /> Apply This Style to All Clips
            </button>
          </div>
        )}
      </div>

      {/* Save Custom Preset Modal */}
      {showSaveModal && (
        <div className="modal-backdrop" onClick={() => setShowSaveModal(false)}>
          <div className="modal-content" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 400 }}>
            <h3>Save Custom Caption Look</h3>
            <p style={{ color: 'var(--text-muted)', fontSize: 13, marginBottom: 12 }}>
              Save your current styling (font, colors, positioning, and animation) so you can reuse it across any project or clip.
            </p>
            <input
              type="text"
              className="input"
              placeholder="e.g. My Viral Yellow Glow"
              value={presetSavedName}
              onChange={(e) => setPresetSavedName(e.target.value)}
              autoFocus
              onKeyDown={(e) => {
                if (e.key === 'Enter') saveCustomPreset();
              }}
              style={{ marginBottom: 16 }}
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <button type="button" className="btn btn-sm" onClick={() => setShowSaveModal(false)}>
                Cancel
              </button>
              <button type="button" className="btn btn-sm btn-primary" onClick={saveCustomPreset}>
                Save Look
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
