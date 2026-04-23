"""카카오톡 자동 발송기 아이콘 생성 (256x256 ICO)"""
from PIL import Image, ImageDraw

def create_icon():
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 둥근 사각형 배경 (카카오 노랑)
    draw.rounded_rectangle([8, 8, size-8, size-8], radius=50, fill="#FEE500")

    # 말풍선 본체
    bx, by, bw, bh = 55, 50, 145, 105
    draw.rounded_rectangle([bx, by, bx+bw, by+bh], radius=25, fill="#3C1E1E")

    # 말풍선 꼬리
    draw.polygon([
        (bx + 25, by + bh - 2),
        (bx + 5, by + bh + 30),
        (bx + 55, by + bh - 2),
    ], fill="#3C1E1E")

    # 번개 마크 (자동 발송)
    cx = bx + bw // 2
    cy = by + bh // 2
    lightning = [
        (cx + 5, cy - 35),
        (cx - 18, cy + 2),
        (cx - 2, cy + 2),
        (cx - 5, cy + 35),
        (cx + 18, cy - 2),
        (cx + 2, cy - 2),
    ]
    draw.polygon(lightning, fill="#FEE500")

    # "AUTO" 텍스트
    draw.text((75, 185), "A U T O", fill="#3C1E1E")

    # 여러 크기로 ICO 저장
    sizes = [(16,16), (32,32), (48,48), (64,64), (128,128), (256,256)]
    imgs = []
    for s in sizes:
        imgs.append(img.resize(s, Image.LANCZOS))

    imgs[-1].save("app_icon.ico", format="ICO", append_images=imgs[:-1], sizes=[s for s in sizes])
    print("아이콘 생성 완료: app_icon.ico")

create_icon()
