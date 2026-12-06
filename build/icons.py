from PIL import Image, ImageDraw

GREEN = (11, 107, 87, 255)
WHITE = (255, 255, 255, 255)


def capsule(size, bg_round=True, scale=1.0):
    S = size * 4
    img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if bg_round:
        d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=GREEN)
    else:
        d.rectangle([0, 0, S, S], fill=GREEN)
    # capsule: rounded rect rotated 45 degrees
    w = int(S * 0.52 * scale)
    h = int(S * 0.235 * scale)
    cap = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cap)
    cd.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill=WHITE)
    # green seam through the middle
    cd.rectangle([w // 2 - int(S * 0.006), 0, w // 2 + int(S * 0.006), h], fill=GREEN)
    cap = cap.rotate(45, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(cap, ((S - cap.width) // 2, (S - cap.height) // 2))
    return img.resize((size, size), Image.LANCZOS)


capsule(192).save('/downloads/dawa/web/icons/icon-192.png')
capsule(512).save('/downloads/dawa/web/icons/icon-512.png')
capsule(512, bg_round=False, scale=0.72).save('/downloads/dawa/web/icons/icon-maskable-512.png')
capsule(180).save('/downloads/dawa/web/icons/apple-touch-icon.png')
print('icons written')
