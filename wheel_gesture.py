def wheel_bounds(x, y, delta, width, height):
    """A short finger swipe near the pointer, kept away from screen edges."""
    if width < 2 or height < 2 or not delta:
        raise ValueError('Invalid scroll gesture')
    margin_x = min(48, (width - 1) / 4)
    margin_y = min(80, (height - 1) / 4)
    x = max(margin_x, min(width - 1 - margin_x, x))
    distance = min(height * .4, min(height * .18, 260) * max(.25, min(3, abs(delta) / 120)))
    half = distance / 2
    y = max(margin_y + half, min(height - 1 - margin_y - half, y))
    direction = 1 if delta > 0 else -1
    return round(x), round(y - direction * half), round(x), round(y + direction * half)
