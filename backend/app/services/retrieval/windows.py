"""Cover long text with overlapping character spans checked by the real tokenizer."""


def text_windows(text, fits, overlap_chars=80):
    if overlap_chars < 0:
        raise ValueError("overlap_chars cannot be negative")
    if fits(text):
        return [text]
    windows, start = [], 0
    while start < len(text):
        low, high = start + 1, len(text)
        end = start
        while low <= high:
            middle = (low + high) // 2
            if fits(text[start:middle]):
                end, low = middle, middle + 1
            else:
                high = middle - 1
        if end == start:
            raise ValueError("Token budget cannot fit even one character plus model context")
        # Prefer a word boundary without losing characters or risking overflow.
        if end < len(text):
            boundary = text.rfind(" ", start + (end - start) // 2, end)
            if boundary > start and fits(text[start:boundary + 1]):
                end = boundary + 1
        windows.append(text[start:end])
        if end == len(text):
            break
        start = end - min(overlap_chars, (end - start) // 4)
    return windows
