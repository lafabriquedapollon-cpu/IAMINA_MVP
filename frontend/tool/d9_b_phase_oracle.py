"""Strict phase-aware pixel oracle for one synthetic D9 desktop witness."""
import math
from PIL import ImageChops, ImageDraw

PREPARING = ('جارٍ التحقق…', 'العادات مخفية. جارٍ التحقق.')
OFF = ('متوقفة', 'عرض الأطعمة المسجّلة كثيرًا في هذه الخزنة خلال هذه الجلسة. لا تُرسل البيانات.')

def rect(value):
    x, y, w, h = (value[k] for k in ('x', 'y', 'w', 'h'))
    assert all(math.isfinite(v) for v in (x, y, w, h)) and w > 0 and h > 0
    return (math.floor(x), math.floor(y), math.ceil(x+w), math.ceil(y+h))

def changed_text_boxes(state, phase):
    expected = PREPARING if phase == 'preparing' else OFF
    result = []
    for label in expected:
        matches = [t for t in state['habitsTexts'] if t['text'] == label]
        assert len(matches) == 1, (phase, label, matches)
        result.append(rect(matches[0]))
    return result

def check_state(state, phase):
    assert phase in ('preparing', 'off')
    assert state['habitsPhase'] == phase
    assert state['generationHeld'] == (phase == 'preparing')
    assert state['meal-habits-action']['enabled'] == (phase == 'off')
    assert state['admitted'] and not state['habitsOptIn']
    assert state['preferenceWrites'] == 0 and state['historyReads'] == 1
    assert state['forbiddenCalls'] == state['errors'] == 0
    assert state['selected'] == ['fries', 'rice'] and state['portionCount'] == 0
    assert state['favorites'] == [] and state['direction'] == 'rtl' and state['scale'] == 1
    assert 'meal-category-rail' not in state
    assert not any(k.startswith('meal-habitual-') for k in state)
    assert not any(t['exceeded'] for t in state['texts'])
    changed_text_boxes(state, phase)
    unexpected = OFF if phase == 'preparing' else PREPARING
    assert not any(t['text'] in unexpected for t in state['habitsTexts'])

def pixel_difference(a, b):
    assert a.mode == b.mode == 'RGB' and a.size == b.size == (1280, 900)
    return ImageChops.difference(a, b)

def restricted_difference(a, b, regions):
    diff = pixel_difference(a, b)
    bbox = diff.getbbox()
    assert bbox is not None, 'Expected a visible change'
    masked = diff.copy()
    draw = ImageDraw.Draw(masked)
    for x0, y0, x1, y1 in regions:
        assert 0 <= x0 < x1 <= a.width and 0 <= y0 < y1 <= a.height
        draw.rectangle((x0, y0, x1-1, y1-1), fill=(0, 0, 0))
    assert masked.getbbox() is None, ('Unexpected pixels', masked.getbbox(), regions)
    return bbox

def _ink_side(a, b, x, y):
    # The synthetic card has a white background and grey-green Arabic ink.
    # Accept only disappearance/appearance of that ink, not arbitrary RGB
    # changes or a moved background/border.
    white = (255, 255, 255)
    pa, pb = a.getpixel((x, y)), b.getpixel((x, y))
    def ink(p):
        return p != white and 0 <= p[0] <= p[2] <= p[1] <= 255
    if pb == white and ink(pa):
        return 0
    if pa == white and ink(pb):
        return 1
    return None

def phase_paint_difference(a, b, text_regions, action):
    # RenderParagraph layout bounds are not ink bounds. Exact macOS WebKit
    # witness 16751960156 showed 14 connected descender pixels at +1/+2
    # rows, no horizontal overhang. Restrict the exception to connected
    # same-polarity ink immediately below the changed Arabic paragraphs.
    # Every other pixel, including the card background, remains exact.
    diff = pixel_difference(a, b)
    bbox = diff.getbbox()
    assert bbox is not None, 'Expected a visible change'
    masked = diff.copy()
    draw = ImageDraw.Draw(masked)
    for x0, y0, x1, y1 in text_regions + [action]:
        assert 0 <= x0 < x1 <= a.width and 0 <= y0 < y1 <= a.height
        draw.rectangle((x0, y0, x1-1, y1-1), fill=(0, 0, 0))
    outside = masked.getbbox()
    if outside is not None:
        for y in range(outside[1], outside[3]):
            for x in range(outside[0], outside[2]):
                if masked.getpixel((x, y)) == (0, 0, 0):
                    continue
                side = _ink_side(a, b, x, y)
                assert side is not None, ('Non-ink overflow', x, y)
                assert any(
                    x0 <= x < x1 and y1 <= y < y1 + 2
                    and all(_ink_side(a, b, x, row) == side
                            for row in range(y1-1, y+1))
                    for x0, y0, x1, y1 in text_regions
                ), ('Disconnected or out-of-range ink', x, y, text_regions)
    return bbox

def same_frame(a, b):
    assert pixel_difference(a, b).getbbox() is None, 'Same-phase rendering changed'

def phase_transition(preparing, off, before, after):
    check_state(before, 'preparing')
    check_state(after, 'off')
    assert rect(before['meal-habits-card']) == rect(after['meal-habits-card'])
    action = rect(before['meal-habits-action'])
    assert action == rect(after['meal-habits-action'])
    before_boxes = changed_text_boxes(before, 'preparing')
    after_boxes = changed_text_boxes(after, 'off')
    delta = pixel_difference(preparing, off)
    for first, second in zip(before_boxes, after_boxes):
        union = (min(first[0], second[0]), min(first[1], second[1]),
                 max(first[2], second[2]), max(first[3], second[3]))
        assert delta.crop(union).getbbox() is not None, ('Missing text change', union)
    assert delta.crop(action).getbbox() is not None, 'Missing button change'
    return phase_paint_difference(preparing, off, before_boxes + after_boxes, action)

def negative_witness(preparing, off, before, after):
    altered = off.copy()
    pixel = altered.getpixel((0, 0))
    altered.putpixel((0, 0), (pixel[0] ^ 255, pixel[1], pixel[2]))
    bad_state = dict(before, **{'meal-habits-action': dict(before['meal-habits-action'], enabled=True)})
    # Three further mutations challenge the narrow ink exception itself.
    text_regions = changed_text_boxes(before, 'preparing') + changed_text_boxes(after, 'off')
    x0, y0, x1, y1 = text_regions[1]
    occupied = text_regions + [rect(after['meal-habits-action'])]
    def clear(x, y):
        return (0 <= x < off.width and 0 <= y < off.height
                and not any(l <= x < r and t <= y < b for l,t,r,b in occupied)
                and preparing.getpixel((x,y)) == off.getpixel((x,y)) == (255,255,255))
    # Pick a blank column under a changed paragraph; no fixed screenshot
    # coordinate and no dependence on the actual glyph's descender count.
    candidates = [x for x in range(x0,x1)
                  if y1+2 < off.height and all(clear(x,y) for y in range(y1,y1+3))
                  and preparing.getpixel((x,y1-1)) == off.getpixel((x,y1-1)) == (255,255,255)]
    assert candidates, 'No blank column to challenge ink exception'
    x = candidates[0]
    disconnected = off.copy()
    disconnected.putpixel((x,y1), (140,160,150))
    nonink = off.copy()
    nonink.putpixel((x,y1), (255,0,0))
    beyond = off.copy()
    beyond.putpixel((x,y1+2), (140,160,150))
    tests = (
        ('disconnected-halo-ink', lambda: phase_transition(preparing, disconnected, before, after)),
        ('non-ink-halo-color', lambda: phase_transition(preparing, nonink, before, after)),
        ('third-overflow-row', lambda: phase_transition(preparing, beyond, before, after)),
        ('outside-phase-regions', lambda: phase_transition(preparing, altered, before, after)),
        ('same-phase-drift', lambda: same_frame(off, altered)),
        ('preparing-action-enabled', lambda: check_state(bad_state, 'preparing')),
    )
    for name, check in tests:
        try:
            check()
        except AssertionError:
            continue
        raise AssertionError(('Negative witness falsely accepted', name))
    return [name for name, _ in tests]
