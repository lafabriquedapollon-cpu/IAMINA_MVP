# D10-A2-R3-R4 — prospective visual acceptance target

Declared before implementation in the canonical Notion roadmap, 2026-12-03.
Baseline: 93d51d13bf3153b52a53d3e38304989797348f83. Isolated synthetic Flutter Web fixture, not product FUE.

- French AFTER heading: exact visible and semantic label Personnalisation, one line, no clipping.
- Narrow French layout (available width below 448 CSS px): base 21 px at both scale settings; 42 px at 200%. Wide French and Arabic: base 25 px. Do not clamp the user's scale.
- Initial heading top 24 CSS px (+/-1), no horizontal overflow, minimum control size 48 CSS px (existing 0.1 px measurement tolerance), theme text contrast >=4.5:1.
- Preserve FR/AR direction, manual favorites, history, OFF default, independent habits, explicit empty state, reload reset, keyboard and existing ARIA checks.
- Keep R2's 120-frame reference intact. The modeled BEFORE remains the old typography. R4 screenshots include three consecutive matching decoded frames sampled at least 150 ms apart, with a finite failure bound. Inspect differences; byte mismatch alone is not a regression.
- Viewports: 390x844, 430x932, 768x1024, 1280x900, using the existing scale/locale/engine matrix. Priority mobile.
- This is a prospective written acceptance target, not an independently authored graphic mockup or certification. A visual Target/Render review and product FUE remain separate gates.
