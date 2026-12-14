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
    regions = before_boxes + after_boxes + [action]
    delta = pixel_difference(preparing, off)
    for first, second in zip(before_boxes, after_boxes):
        union = (min(first[0], second[0]), min(first[1], second[1]),
                 max(first[2], second[2]), max(first[3], second[3]))
        assert delta.crop(union).getbbox() is not None, ('Missing text change', union)
    assert delta.crop(action).getbbox() is not None, 'Missing button change'
    return restricted_difference(preparing, off, regions)

def negative_witness(preparing, off, before, after):
    altered = off.copy()
    pixel = altered.getpixel((0, 0))
    altered.putpixel((0, 0), (pixel[0] ^ 255, pixel[1], pixel[2]))
    bad_state = dict(before, **{'meal-habits-action': dict(before['meal-habits-action'], enabled=True)})
    tests = (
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
