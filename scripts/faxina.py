"""Monthly cleanup so the repo stays small: shrink photo uploads to WebP, re-encode heavy videos,
drop media no listing uses. Run from the repo root; the workflow then rewrites history to one commit."""
import json, os, re, shutil, subprocess, sys
from PIL import Image, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
MAX_PX, PHOTO_OK = 1600, 600_000          # a WebP above 600 KB or 1600 px gets re-encoded
VIDEO_OK = 10_000_000                      # videos above 10 MB get re-encoded
SOURCES = ["build.py", "site.js", "site.css", ".pages.yml"]   # hand-written files that may name media


def free_name(path):
    """img/x.webp taken by another file -> img/x-1.webp."""
    base, ext = os.path.splitext(path)
    n, out = 1, path
    while os.path.exists(out):
        out, n = f"{base}-{n}{ext}", n + 1
    return out


def to_webp(src, dst):
    im = ImageOps.exif_transpose(Image.open(src))
    im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
    im.thumbnail((MAX_PX, MAX_PX), Image.LANCZOS)
    im.save(dst, "WEBP", quality=80, method=6)


def listings():
    d = "data/imoveis"
    return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".json")]


def rewrite(value, renames):
    """Swap renamed media paths inside any JSON value, keeping the CMS prefix ('/img/..' or full URL)."""
    if isinstance(value, str):
        for old, new in renames.items():
            if value.endswith(old):
                return value[: -len(old)] + new
        return value
    if isinstance(value, list):
        return [rewrite(v, renames) for v in value]
    if isinstance(value, dict):
        return {k: rewrite(v, renames) for k, v in value.items()}
    return value


def main():
    saved = 0
    renames = {}

    # 1. Photos: jpg/png -> WebP; oversized WebP re-encoded in place.
    for f in sorted(os.listdir("img")):
        p = os.path.join("img", f)
        if not os.path.isfile(p):
            continue                                   # img/_web is a build output
        ext = os.path.splitext(f)[1].lower()
        before = os.path.getsize(p)
        if ext in (".jpg", ".jpeg", ".png"):
            dst = free_name(os.path.splitext(p)[0] + ".webp")
            to_webp(p, dst)
            os.remove(p)
            renames[p] = dst
            saved += before - os.path.getsize(dst)
        elif ext == ".webp":
            with Image.open(p) as im:
                big = max(im.size) > MAX_PX
            if big or before > PHOTO_OK:
                tmp = p + ".tmp.webp"
                to_webp(p, tmp)
                if os.path.getsize(tmp) < before:
                    os.replace(tmp, p)
                    saved += before - os.path.getsize(p)
                else:
                    os.remove(tmp)

    for j in listings():
        data = json.load(open(j, encoding="utf-8"))
        new = rewrite(data, renames)
        if new != data:
            with open(j, "w", encoding="utf-8") as fh:
                json.dump(new, fh, ensure_ascii=False, indent=2)
                fh.write("\n")

    # 2. Videos above 10 MB: 1080 px, H.264, no audio (the site plays them muted).
    if shutil.which("ffmpeg"):
        for f in sorted(os.listdir("vid")):
            p = os.path.join("vid", f)
            if not f.lower().endswith(".mp4") or os.path.getsize(p) <= VIDEO_OK:
                continue
            tmp = p + ".tmp.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", p,
                            "-vf", "scale='min(1080,iw)':-2", "-c:v", "libx264", "-crf", "27",
                            "-preset", "slow", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", tmp],
                           check=True)
            before = os.path.getsize(p)
            if os.path.getsize(tmp) < before:
                os.replace(tmp, p)
                saved += before - os.path.getsize(p)
            else:
                os.remove(tmp)
    else:
        print("ffmpeg ausente: vídeos não comprimidos", file=sys.stderr)

    # 3. Media no listing or source file mentions (e.g. photos of a deleted listing).
    text = "".join(open(f, encoding="utf-8").read() for f in listings() + SOURCES if os.path.exists(f))
    removed = []
    for d in ("img", "vid"):
        for f in sorted(os.listdir(d)):
            p = os.path.join(d, f)
            if os.path.isfile(p) and not re.search(r'(?<![\w.-])' + re.escape(f) + r'(?![\w.-])', text):
                saved += os.path.getsize(p)
                os.remove(p)
                removed.append(p)

    print(f"convertidas: {len(renames)}  removidas: {len(removed)} {removed}  economia: {saved / 1e6:.1f} MB")


assert rewrite({"f": ["/img/a.jpg", "img/b.png"]}, {"img/a.jpg": "img/a.webp"}) == {"f": ["/img/a.webp", "img/b.png"]}

if __name__ == "__main__":
    main()
