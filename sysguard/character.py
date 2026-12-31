"""Внешность персонажей: из чего состоят и как рисуются."""

import random
import re

from PySide6.QtGui import QColor

from .style import C

WIDTH, HEIGHT = 180, 170
INK = "#2b2547"
COLORS = {"hair": "Волосы", "tips": "Кончики волос", "eyes": "Глаза", "skin": "Кожа", "cloth": "Одежда"}
PARTS = {
    "style": ("Причёска", {"long": "Длинная", "bob": "Каре", "tails": "Хвостики", "pony": "Хвост", "short": "Короткая"}),
    "bangs": ("Чёлка", {"soft": "Мягкая", "straight": "Прямая", "side": "Набок", "spiky": "Острая"}),
    "ears": ("На голове", {"headset": "Наушники", "cat": "Кошка", "fox": "Лиса", "bow": "Бант", "none": "Ничего"}),
    "outfit": ("Наряд", {"hoodie": "Худи", "sailor": "Матроска", "blazer": "Пиджак"}),
    "glasses": ("Очки", {"no": "Нет", "yes": "Есть"}),
}


def _look(name, hair, tips, eyes, skin, cloth, style, bangs, ears, outfit, glasses="no"):
    return dict(name=name, hair=hair, tips=tips, eyes=eyes, skin=skin, cloth=cloth, style=style,
                bangs=bangs, ears=ears, outfit=outfit, glasses=glasses)


PRESETS = {
    "safi": _look("Сэйфи", "#a0acff", "#b48cf0", "#5fd8dc", "#ffece3", "#39406b",
                  "long", "soft", "headset", "hoodie"),
    "yuki": _look("Юки", "#eaf1ff", "#a9c6f2", "#5b8df0", "#fff3ee", "#3c5a8c",
                  "bob", "straight", "none", "sailor", "yes"),
    "hana": _look("Хана", "#ff9fc4", "#ffcf9e", "#6cc987", "#ffece3", "#d64f7f",
                  "tails", "soft", "bow", "sailor"),
    "ren": _look("Рэн", "#4a4f6e", "#2f3350", "#f0b440", "#fbe0d0", "#7a2f42",
                 "short", "spiky", "none", "blazer"),
    "akari": _look("Акари", "#ff9a4d", "#ffd9a0", "#e0623c", "#ffe8da", "#2f6b62",
                   "pony", "side", "fox", "hoodie"),
}


def clean(look) -> dict:
    """Внешность из настроек: непонятные значения заменяются обычными, в рисунок попадает только проверенное."""
    look, result = look if isinstance(look, dict) else {}, dict(PRESETS["safi"])
    name = look.get("name")
    if isinstance(name, str) and name.strip():
        result["name"] = name.strip()[:20]
    for key in COLORS:
        if isinstance(look.get(key), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", look[key]):
            result[key] = look[key]
    for key, (_, options) in PARTS.items():
        if isinstance(look.get(key), str) and look[key] in options:
            result[key] = look[key]
    return result


def surprise(name: str) -> dict:
    """Случайная внешность."""
    def color(low, high, light):
        return QColor.fromHsv(random.randrange(360), random.randint(low, high), light).name()
    look = {key: random.choice(list(options)) for key, (_, options) in PARTS.items()}
    return look | dict(name=name, hair=color(40, 150, 245), tips=color(40, 170, 240), eyes=color(120, 200, 225),
                       skin=random.choice(("#fff3ee", "#ffece3", "#fbe0d0", "#dba983", "#a9745a")),
                       cloth=color(90, 170, 130))


def mirror(shape):
    return shape + f'<g transform="translate({WIDTH} 0) scale(-1 1)">{shape}</g>'


def fill(path, color, alpha=1):
    return f'<path d="{path}" fill="{color}" opacity="{alpha}"/>'


def shape(path, color, width=1.4, edge=INK):
    return (f'<path d="{path}" fill="{color}" stroke="{edge}" stroke-width="{width}" '
            'stroke-linejoin="round" stroke-linecap="round"/>')


def line(path, width=1.4, color=INK):
    return shape(path, "none", width, color)


# Слова заглавными буквами заменяются цветами в layers(). Линии цветные: темнее того, что обводят.
def back(path):
    return shape(path, "url(#deep)", 1.5, "HAIRLINE")


CAP = back("M90 10C58 10 40 34 40 68C40 80 43 90 50 95L130 95C137 90 140 80 140 68C140 34 122 10 90 10z")
HAIR = {
    "long": back("M90 10C58 10 38 34 38 68C38 98 36 124 20 158C27 156 32 153 36 149C34 156 32 161 29 166C40 162 48 155"
                 " 52 147L128 147C132 155 140 162 151 166C148 161 146 156 144 149C148 153 153 156 160 158C144 124"
                 " 142 98 142 68C142 34 122 10 90 10z")
            + mirror(fill("M42 92C43 116 40 134 33 150C46 136 49 116 42 92zM52 120C53 134 50 146 44 156C55 148 58 134 52 120z",
                          "DEEP", 0.55)),
    "bob": back("M90 10C58 10 38 34 38 68C38 90 35 108 41 126C45 124 48 122 50 119C51 125 54 130 59 133C61 129 62 126"
                " 63 122L117 122C118 126 119 129 121 133C126 130 129 125 130 119C132 122 135 124 139 126C145 108 142 90"
                " 142 68C142 34 122 10 90 10z") + mirror(fill("M46 96C44 108 46 118 51 127C55 118 52 106 46 96z", "DEEP", 0.5)),
    "tails": mirror(back("M44 44C24 40 8 62 8 92C8 118 14 134 4 160C14 158 20 152 23 145C23 153 21 160 18 167C32 160 40 142"
                         " 38 120C36 98 40 78 52 60z")
                    + fill("M34 58C18 74 16 100 20 122C22 136 19 146 14 154C28 142 28 122 26 104C24 86 27 70 34 58z", "DEEP", 0.45)
                    + shape("M38 44l9-5 7 14-8 6z", "CLOTH", 1.3, "CLOTHLINE")) + CAP,
    "pony": back("M116 20C144 10 166 34 164 74C163 100 164 122 176 142C168 143 162 140 158 135C159 142 162 148 166 153"
                 "C148 150 138 134 139 112C140 82 134 56 112 42z")
            + fill("M140 28C156 44 154 74 151 98C150 118 154 134 162 146C146 134 143 116 145 96C148 70 150 48 140 28z", "DEEP", 0.45)
            + CAP,
    "short": back("M90 10C58 10 38 32 36 64C35 78 32 90 26 102C33 101 38 99 41 96C41 104 43 111 47 117C51 113 53 109 54 104"
                  "L126 104C127 109 129 113 133 117C137 111 139 104 139 96C142 99 147 101 154 102C148 90 145 78 144 64"
                  "C142 32 122 10 90 10z"),
}
BANGS = {
    "soft": "M90 15C62 15 45 36 44 66C43 88 45 108 40 130C47 124 52 114 53.500 102C55 92 55 82 57 72C58 76 59 79 61 82"
            "C62 74 65 66 70 58C69 66 70 72 73 77C75 68 79 60 84 54C83 68 85 80 90 90C92 78 93 66 94 55C97 64 102 72 108 77"
            "C107 70 107 64 107 58C111 66 116 75 120 82C122 78 123 75 123 72C125 82 125 92 126.500 102C128 114 133 124"
            " 140 130C135 108 137 88 136 66C135 36 118 15 90 15z",
    "straight": "M90 15C62 15 45 36 44 66C43 86 44 104 42 123L56 121C58 106 57 90 58 75L66 77 68 70 70 77.500 82 78.500 84 70"
                " 86 79 98 78.500 101 69 102.500 78 112 77.500 114 70 116 77 122 75C123 90 122 106 124 121L138 123"
                "C136 104 137 86 136 66C135 36 118 15 90 15z",
    "side": "M90 15C62 15 45 36 44 66C43 88 45 108 40 130C47 124 52 114 53.500 102C55 92 54 82 57 72C57 60 62 48 71 37"
            "C74 54 86 69 101 80C96 72 94 66 93 59C99 69 108 77 118 83C113 75 111 69 110 62C114 70 119 76 123 80"
            "C125 88 125 94 126.500 102C128 114 133 124 140 130C135 108 137 88 136 66C135 36 118 15 90 15z",
    "spiky": "M90 13C62 13 44 34 43 64C42 78 42 88 36 98C44 97 48 93 51 88C51 96 52 102 55 108C57 98 56 86 57 74C58 78 60 81"
             " 62 84C62 75 65 66 70 60C70 69 73 76 78 81C78 73 81 64 86 56C87 68 91 79 97 87C96 76 97 66 100 57"
             "C103 66 108 74 114 80C112 73 112 67 112 62C116 70 119 76 122 79C123 88 123 98 125 108C128 102 129 96 129 88"
             "C132 93 136 97 144 98C138 88 138 78 137 64C136 34 118 13 90 13z",
}
AHOGE = shape("M86 22C82 8 90 1 102 3C95 6 92 11 94 22z", "HAIR", 1.2, "HAIRLINE")
LOCKS = (   # тени между прядями, резкие, как в рисованной анимации
    fill("M70 60C70 46 76 33 86 24C80 35 76 47 70 60zM84 56C83 44 86 33 90 22C89 34 88 45 84 56zM94 57C95 45 94 34 91 22"
         "C98 33 99 45 94 57zM107 60C105 46 101 34 94 24C105 33 111 46 107 60zM50 92C48 64 56 42 72 27C62 42 56 62 55 80z"
         "M130 92C132 64 124 42 108 27C118 42 124 62 125 80z", "HAIRDARK", 0.8)
    + line("M62 72C62 56 68 42 78 30M116 72C117 56 112 42 102 30", 0.8, "HAIRDARK"))
SIDE_LOCKS = (   # чёлка набок: пряди идут от пробора вправо
    fill("M93 60C86 50 79 42 73 33C84 41 92 50 93 60zM110 63C104 50 93 38 80 28C97 36 108 48 110 63z"
         "M130 92C132 64 124 42 104 25C118 40 124 62 125 80zM49 92C47 64 54 44 68 30C58 46 54 64 53 84z", "HAIRDARK", 0.8)
    + line("M101 78C92 66 80 54 73 42M118 80C110 62 98 46 84 34", 0.8, "HAIRDARK"))
SIDE_SHINE = fill("M84 31C98 33 114 40 125 53L120 50 117 56 111 47 107 51 101 42 97 45 92 37 88 38z", "HAIRLIGHT", 0.85)
SHINE = fill("M53 54C58 43 68 36 81 34L78 41 75 39 71 46 68 42 63 50 60 47zM98 34C109 35.500 118 41 125 52L120 49 118 55"
             " 113 46 110 50 105 41 101 43z", "HAIRLIGHT", 0.85)
BAND = "M41 74C38 34 58 10 90 10S142 34 139 74"
EARS = {
    "headset": line(BAND, 6) + line(BAND, 3.6, "#e9ecf8") + mirror(
        shape("M47 35L45 9 67 20z", "#e9ecf8") + fill("M51 28l-1-11 10 5z", "GLOW")
        + '<rect x="35" y="66" width="12" height="26" rx="6" fill="#e9ecf8" stroke="#2b2547" stroke-width="1.400"/>'
        '<rect x="38.500" y="72" width="4.500" height="14" rx="2.200" fill="GLOW"/>'),
    "cat": mirror(shape("M45 44C42 29 43 16 47 5C57 10 67 17 75 26z", "HAIR", 1.4, "HAIRLINE")
                  + fill("M50 36C48 27 48 20 50 13C56 16 62 21 66 26z", "#f7a9b8")),
    "fox": mirror(shape("M40 50C35 30 36 12 42 0C55 6 67 15 75 27z", "HAIR", 1.4, "HAIRLINE")
                  + fill("M46 40C43 28 43 18 45 10C53 14 61 20 66 27z", "#fff4ea")
                  + fill("M39 19C39 11 40 5 42 0C47 2 51 5 55 8C49 10 43 14 39 19z", "HAIRLINE", 0.75)),
    "bow": shape("M124 30C116 20 108 17 102 18C102 28 106 36 114 40zM124 30C128 19 135 14 142 14C145 23 142 32 133 38z"
                 "M121 33L112 52 120 49 124 55 126 34zM127 33L139 49 131 49 129 56 124 34z", "CLOTH", 1.3, "CLOTHLINE")
           + shape("M119 27h9v9h-9z", "TRIM", 1.3, "CLOTHLINE"),
    "none": "",
}
SHIELD = "l5 1.800v3.500c0 2.500-2 4.200-5 5.300-3-1.100-5-2.800-5-5.300v-3.500z"
TORSO = "M28 170C30 153 40 146 57 142C67 139.500 75 137 80 132H100C105 137 113 139.500 123 142C140 146 150 153 152 170z"
NECK = (fill("M82.500 110H97.500V130C99 134 103 136 107 138L90 153 73 138C77 136 81 134 82.500 130z", "SKIN")
        + fill("M82.500 112H97.500V124C95 131 88 133 82.500 127z", "SHADOW")
        + line("M82.500 122V130C81 134 78 136 74 138M97.500 122V130C99 134 102 136 106 138", 1.1, "SKINLINE"))
FOLDS = fill("M152 170C150 153 140 146 123 142C134 150 138 160 137 170zM46 170C46 161 49 155 54 150C52 158 52 164 53 170z"
             "M66 170C64 163 64 158 65 153C68 159 70 164 71 170z", "FOLD", 0.8)
OUTFITS = {
    "hoodie": shape(TORSO, "CLOTH", 1.5, "CLOTHLINE") + FOLDS + NECK
              + shape("M74 134C65 138 60 143 60 149C68 157 79 162 90 163C101 162 112 157 120 149C120 143 115 138 106 134"
                      "C106 143 99 150 90 153C81 150 74 143 74 134z", "TRIM", 1.4, "CLOTHLINE")
              + fill("M120 149C120 143 115 138 106 134C107 144 103 152 92 158C103 158 113 154 120 149z", "FOLD", 0.55)
              + line("M81 160v9M99 160v9", 2, "#eef0fa") + fill(f"M120 156{SHIELD}", "GLOW"),
    "sailor": shape(TORSO, "#fbfbff", 1.5, "#7c83a6") + FOLDS.replace("FOLD", "#c9cfe6") + NECK
              + shape("M74 134L90 157 106 134C114 137 120 140 124 145L112 165 90 158 68 165 56 145C60 140 66 137 74 134z",
                      "CLOTH", 1.4, "CLOTHLINE")
              + line("M61 146L71 160 89 154.500M119 146L109 160 91 154.500", 1.2, "#ffffff")
              + shape("M90 158C83 151 75 151 72 154C73 161 79 165 88 162zM90 158C97 151 105 151 108 154C107 161 101 165 92 162z"
                      "M88 160L82 170H88L90 163 92 170H98L92 160z", "TRIM", 1.2, "CLOTHLINE")
              + fill(f"M90 153.500{SHIELD}", "GLOW"),
    "blazer": shape(TORSO, "CLOTH", 1.5, "CLOTHLINE") + FOLDS + NECK
              + shape("M75 135L90 151 105 135 109 141 96 170H84L71 141z", "#fbfbff", 1.2, "#7c83a6")
              + shape("M87 151h6l2 5-1.500 14h-7L85 156z", "TRIM", 1.2, "CLOTHLINE")
              + shape("M73 134L62 141 66 151 61 154 80 170H86zM107 134L118 141 114 151 119 154 100 170H94z",
                      "CLOTH", 1.4, "CLOTHLINE") + fill(f"M127 154{SHIELD}", "GLOW"),
}
HEAD = "M52 68C51 84 53 96 60 105C68 114 81 121.500 90 124C99 121.500 112 114 120 105C127 96 129 84 128 68C128 45 112 34 90 34S52 45 52 68z"
BLUSH = ('<ellipse cx="63" cy="104" rx="8" ry="4.500" fill="url(#blush)"/>'
         '<ellipse cx="117" cy="104" rx="8" ry="4.500" fill="url(#blush)"/>')
NOSE = line("M90.500 104.500l1.300 1.700-1.800.500", 1, "SKINLINE")
GLASSES = (mirror('<rect x="57.500" y="77" width="28" height="23" rx="8" fill="#ffffff" fill-opacity="0.120" '
                  f'stroke="{INK}" stroke-width="1.500"/>') + line("M85.500 86q4.500-2.500 9 0", 1.500)
           + line("M63 82l5-2M100 82l5-2", 1.200, "#ffffff"))
# Где на рисунке лежит слой (x, y, ширина, высота): пустое место не рисуем
AREAS = {"body": (24, 104, 132, 66), "cheeks": (52, 96, 76, 16), "eyes": (50, 62, 80, 42),
         "glasses": (54, 72, 72, 32), "marks": (54, 56, 72, 66)}


def iris(x):
    return (f'<ellipse cx="{x}" cy="86" rx="8" ry="12.300" fill="url(#iris)" stroke="IRISLINE" stroke-width="1.100"/>'
            f'<ellipse cx="{x}" cy="86.500" rx="3.300" ry="5.600" fill="IRISLINE"/>'
            + fill(f"M{x - 5} 92C{x - 3} 97.500 {x + 3} 97.500 {x + 5} 92C{x + 2.5} 94.500 {x - 2.5} 94.500 {x - 5} 92z", "IRISLIGHT", 0.9)
            + f'<ellipse cx="{x - 2.8}" cy="82" rx="2.500" ry="3.300" fill="#fff"/>'
              f'<circle cx="{x + 3.2}" cy="92" r="1.300" fill="#fff"/>')


WHITE = fill("M61.500 85C62.500 78 67 74.500 73 74.500C79 74.500 82.500 78.500 82.500 86C82.500 94 79 99 73 99C67 99 62.500 94 61.500 85z", "#ffffff")
LASHES = (fill("M61.500 85C62.500 78 67 74.500 73 74.500C79 74.500 82.500 78.500 82.500 85C80 80.500 77 79.500 73 79.500C68 79.500 64 81 61.500 85z", "#5b5480", 0.35)
          + fill("M59 86C60 77 66 71.500 73.500 71.500C79.500 71.500 83.500 75.500 84 82C81.500 77.500 78 75.800 73.500 75.800"
                 "C68 75.800 64 79 62.500 85.500L61 91C60.800 89 60.300 87.500 59 86zM61.500 79L55.500 76.500 60 82.500zM60 83.500L54.500 83 59.500 87z", INK)
          + line("M63.500 96C65 98.500 68 99.800 71 100", 0.9, "SKINLINE")
          + line("M64.500 70.500C69 67.500 75 67 80 69", 0.9, "SKINLINE"))
OPEN = mirror(WHITE) + iris(73) + iris(107) + mirror(LASHES)
HALF = f'<g transform="translate(0 36.500) scale(1 0.620)">{OPEN}</g>'      # уставшие, полуприкрытые
KEEN = f'<g transform="translate(0 14.500) scale(1 0.840)">{OPEN}</g>'      # прищур
CLOSED = mirror(fill("M60 87C66 94.500 78 94.500 84 88C78 91.800 67 91.500 60 87zM62.500 89L57.500 92 64 91.200zM67 91L64.500 95 69.500 92z", INK)
                + line("M65 82C69 80 75 80 79 82", 0.9, "SKINLINE"))
SMILING = mirror(fill("M60.500 92C64 80 79 79 84 90C78 83.500 67 84 60.500 92zM62.500 87L56.500 86.500 61 90z", INK))


def brows(path, width=1.6):
    return mirror(line(path, width, "HAIRLINE"))


def mouth(path):
    return shape(path, "#c4566a", 1.1, "#7a2f45")


SOFT = brows("M63 65.500C68 62 75 61.500 80 63")
SWEAT = shape("M124 50C128 56 129.500 59 129.500 61.500A4.500 4.500 0 0 1 120.500 61.500C120.500 59 121.500 56 124 50z", "#c4ecff", 1, "#5c9cc4")
MOODS = {   # глаза, рот и брови, предмет поверх (двигается отдельно)
    "calm": (OPEN, SOFT + line("M85.500 111.500C88 113.800 92 113.800 94.500 111.500", 1.300, "#7a2f45"), ""),
    "sleep": (CLOSED, SOFT + mouth("M88 112C88 110.500 92 110.500 92 112C92 114.500 88 114.500 88 112z"),
              line("M150 34h9l-9 11h9M162 14h7l-7 9h7", 2, "GLOW")),
    "tired": (HALF, brows("M63 64C68 62.500 75 61 80 60") + line("M85 113.500C87 111 88.500 111.500 90 112.500S93 114 95 112", 1.300, "#7a2f45"), SWEAT),
    "scan": (OPEN, SOFT + line("M87 112h6", 1.300, "#7a2f45"),
             '<circle cx="107" cy="88" r="16" fill="#bfe4ff" fill-opacity="0.200"/>'
             + line("M118.500 99.500L133 115", 6) + line("M118.500 99.500L133 115", 3.400, "#e8b04f")
             + f'<circle cx="107" cy="88" r="16" fill="none" stroke="{INK}" stroke-width="4.200"/>'
             '<circle cx="107" cy="88" r="16" fill="none" stroke="#e8b04f" stroke-width="2"/>'
             + line("M97 82C99 78.500 102 76.500 105 76", 1.500, "#ffffff")),
    "warn": (OPEN, brows("M63 66C68 63 75 60 80 58.500") + line("M86 113.500C88 111 92 111 94 113.500", 1.300, "#7a2f45"), SWEAT),
    "critical": (KEEN, brows("M62 61C68 62.500 75 65.500 81 69", 2) + mouth("M85.500 110C88 109 92 109 94.500 110L93 115C91 116 89 116 87 115z"), ""),
    "happy": (SMILING, SOFT + mouth("M84 109.500C88 111 92 111 96 109.500C95.500 114.500 93 117.500 90 117.500S84.500 114.500 84 109.500z")
              + fill("M86 110.300C88.500 111.200 91.500 111.200 94 110.300L93.500 112H86.500z", "#ffffff"), ""),
}


def blend(first: QColor, second: QColor, part: float) -> str:
    return QColor(*(round(a + (b - a) * part) for a, b in zip(first.getRgb()[:3], second.getRgb()[:3]))).name()


def blinks(mood: str) -> bool:
    return MOODS[mood][0] in (OPEN, HALF, KEEN)


def layers(look: dict, mood: str, blink: bool = False) -> dict:
    """Рисунок по слоям, снизу вверх: каждый двигается сам по себе. look уже проверен clean()."""
    eyes, face, extra = MOODS[mood]
    if blink and blinks(mood):
        eyes = CLOSED
    hair, tips, cloth, skin, eye = (QColor(look[key]) for key in ("hair", "tips", "cloth", "skin", "eyes"))
    warm = QColor.fromHsv(max(0, skin.hsvHue() - 8), min(255, skin.hsvSaturation() + 38), int(skin.value() * 0.93))
    ink, red = QColor(INK), QColor("#ff6f88")
    values = {
        "HAIRLINE": blend(hair.darker(230), ink, 0.35), "HAIRDARK": blend(hair, QColor("#4a3a86"), 0.32),
        "HAIRLIGHT": blend(hair, QColor("#ffffff"), 0.6), "HAIR": hair.name(),
        "DEEP": blend(hair, QColor("#33265f"), 0.62),
        "CLOTHLINE": blend(cloth.darker(210), ink, 0.4), "CLOTH": cloth.name(), "FOLD": blend(cloth, ink, 0.4),
        "TRIM": blend(cloth, QColor("#ffffff"), 0.22),
        "SKINLINE": blend(warm, QColor("#6b2438"), 0.55), "SHADOW": warm.name(), "SKIN": skin.name(),
        "IRISLINE": blend(eye.darker(320), ink, 0.4), "IRISLIGHT": blend(eye, QColor("#ffffff"), 0.55),
        "GLOW": {"critical": C.CRITICAL, "warn": C.WARN, "tired": C.WARN}.get(mood, C.OK)}
    stops = {"hair": ((0, hair, 1), (0.55, hair, 1), (1, QColor(blend(hair, tips, 0.6)), 1)),
             "deep": ((0, QColor(blend(hair, QColor("#3d2f70"), 0.5)), 1), (0.5, QColor(blend(hair, QColor("#3d2f70"), 0.38)), 1),
                      (1, QColor(blend(tips, QColor("#3d2f70"), 0.12)), 1)),
             "iris": ((0, eye.darker(260), 1), (0.4, eye.darker(145), 1), (1, eye.lighter(125), 1))}

    def ramp(items):
        return "".join(f'<stop offset="{at}" stop-color="{color.name()}" stop-opacity="{alpha}"/>'
                       for at, color, alpha in items)
    defs = "".join(f'<linearGradient id="{name}" x1="0" y1="0" x2="0" y2="1">{ramp(items)}</linearGradient>'
                   for name, items in stops.items())
    blush = 0.75 if mood in ("happy", "tired") else 0.38
    defs += ('<radialGradient id="blush" cx="0.500" cy="0.500" r="0.500">'
             f'{ramp(((0, red, blush), (1, red, 0)))}</radialGradient>')
    ears, bangs = EARS[look["ears"]], BANGS[look["bangs"]]
    behind = look["ears"] in ("cat", "fox")
    parts = {
        "hair": HAIR[look["style"]],
        "body": OUTFITS[look["outfit"]],
        "base": shape(HEAD, "SKIN", 1.3, "SKINLINE"),
        # тень от чёлки: та же фигура, сдвинутая вниз. Рисуется только поверх base
        "shadow": f'<g transform="translate(1 5)">{fill(bangs, "#a0506e", 0.26)}</g>',
        "cheeks": BLUSH + NOSE,
        "eyes": eyes,
        "glasses": GLASSES if look["glasses"] == "yes" else "",
        "front": (ears if behind else "") + AHOGE + shape(bangs, "url(#hair)", 1.4, "HAIRLINE")
                 + (SIDE_LOCKS + SIDE_SHINE if look["bangs"] == "side" else LOCKS + SHINE)
                 + ("" if behind else ears),
        "marks": face,
        "extra": extra,
    }
    result = {}
    for name, body in parts.items():
        for word, value in values.items():
            body = body.replace(word, value)
        if body:
            result[name] = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}">'
                            f'<defs>{defs}</defs>{body}</svg>')
    return result
