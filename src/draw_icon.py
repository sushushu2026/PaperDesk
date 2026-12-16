"""Render the PaperDesk mark and its native Windows icon sizes."""
from pathlib import Path

from PIL import Image, ImageDraw


def icon(size):
    scale = 4
    image = Image.new("RGBA", (256 * scale, 256 * scale))
    draw = ImageDraw.Draw(image)

    def point(xy):
        return tuple(round(value * scale) for value in xy)

    def rounded(bounds, radius, color):
        draw.rounded_rectangle(point(bounds), radius=radius * scale, fill=color)

    def polygon(points, color):
        draw.polygon([point(xy) for xy in points], fill=color)

    rounded((12, 12, 244, 244), 50, "#2D3779")
    polygon(((70, 48), (151, 48), (188, 86), (188, 202), (70, 202)), "#F2F3FF")
    polygon(((151, 48), (188, 86), (151, 86)), "#AAB7F4")
    rounded((89, 91, 131, 101), 4, "#6976B3")
    rounded((89, 112, 166, 121), 4, "#9CA7D7")
    rounded((89, 174, 146, 183), 4, "#9CA7D7")
    rounded((58, 134, 198, 161), 7, "#FFC966")
    rounded((88, 144, 162, 151), 3, "#573B4A")
    return image.resize((size, size), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    directory = Path(__file__).resolve().parent
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    images = [icon(size) for size in sizes]
    images[-1].save(directory / "PaperDesk.png")
    images[-1].save(directory / "PaperDesk.ico", sizes=[image.size for image in images],
                    append_images=images[:-1])
