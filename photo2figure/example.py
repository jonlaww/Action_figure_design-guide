"""Draws a plain mannequin, front and side, to try the pipeline without your own pictures. usage: python example.py folder"""
import sys
from pathlib import Path
from PIL import Image, ImageDraw
def limb(d, a, b, ra, rb, c):
    n = 60
    for i in range(n+1): t = i/n; x, y, r = a[0]+(b[0]-a[0])*t, a[1]+(b[1]-a[1])*t, ra+(rb-ra)*t; d.ellipse((x-r, y-r, x+r, y+r), fill=c)
def draw(out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); skin, top, leg, shoe = (190, 140, 110), (70, 110, 150), (90, 80, 120), (60, 50, 50)
    im = Image.new('RGB', (1000, 1500), (244, 244, 240)); d = ImageDraw.Draw(im)
    for s in (-1, 1):
        X = lambda v: 500+s*v
        limb(d, (X(70), 800), (X(88), 1080), 66, 46, leg); limb(d, (X(88), 1080), (X(96), 1350), 47, 28, leg); limb(d, (X(96), 1370), (X(104), 1410), 32, 34, shoe)
        limb(d, (X(118), 400), (X(205), 580), 40, 33, top); limb(d, (X(205), 580), (X(275), 740), 33, 24, skin); limb(d, (X(280), 752), (X(312), 828), 24, 15, skin)
    limb(d, (500, 420), (500, 600), 112, 88, top); d.rounded_rectangle((372, 352, 628, 470), 55, fill=top); limb(d, (500, 640), (500, 750), 90, 112, leg); limb(d, (500, 250), (500, 350), 38, 40, skin); d.ellipse((418, 60, 582, 300), fill=skin); im.save(out/'front.png')
    im = Image.new('RGB', (1000, 1500), (244, 244, 240)); d = ImageDraw.Draw(im)
    limb(d, (490, 800), (505, 1080), 78, 50, leg); limb(d, (500, 1080), (480, 1350), 52, 32, leg); d.rounded_rectangle((440, 1350, 610, 1444), 36, fill=shoe); limb(d, (505, 420), (500, 600), 84, 66, top); limb(d, (498, 640), (488, 750), 70, 88, leg); limb(d, (492, 250), (490, 350), 40, 44, skin); d.ellipse((405, 60, 602, 300), fill=skin); im.save(out/'side.png')
if __name__ == '__main__': draw(sys.argv[1])
