#!/usr/bin/env python3
"""Screenshot or animated GIF of the running GUI (headless Chromium through Playwright).

  python -m ntnfo.gui.shot --url http://127.0.0.1:8080 --out docs/gui.png
  python -m ntnfo.gui.shot --url http://127.0.0.1:8080 --gif docs/demo.gif --seconds 60 --fps 2
"""
import argparse
import io
import time

from playwright.sync_api import sync_playwright


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8080")
    p.add_argument("--out", default="")
    p.add_argument("--gif", default="")
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--fps", type=float, default=2)
    p.add_argument("--wait", type=float, default=6.0)
    p.add_argument("--width", type=int, default=1600)
    p.add_argument("--height", type=int, default=980)
    p.add_argument("--gif-width", type=int, default=1200)
    a = p.parse_args()
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": a.width, "height": a.height}, device_scale_factor=1)
        page.goto(a.url)
        page.wait_for_timeout(a.wait * 1000)
        if a.out:
            page.screenshot(path=a.out, full_page=True)
            print("saved", a.out)
        if a.gif:
            from PIL import Image
            frames = []
            t_end = time.monotonic() + a.seconds
            while time.monotonic() < t_end:
                t0 = time.monotonic()
                img = Image.open(io.BytesIO(page.screenshot(full_page=True))).convert("RGB")
                h = int(img.height * a.gif_width / img.width)
                frames.append(img.resize((a.gif_width, h), Image.LANCZOS).quantize(colors=128, dither=Image.NONE))
                time.sleep(max(0.0, 1.0 / a.fps - (time.monotonic() - t0)))
            frames[0].save(a.gif, save_all=True, append_images=frames[1:], duration=int(1000 / a.fps), loop=0,
                           optimize=True)
            print("saved", a.gif, len(frames), "frames")
        b.close()


if __name__ == "__main__":
    main()
