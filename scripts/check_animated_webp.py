# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

from sift.kernel import webp
from sift.kernel.config import Settings
from sift.kernel.ingress import Kind, Origin, verify_decodable, verify_ingress
from sift.slices.media_jobs import ffmpeg


async def check(source: Path, settings: Settings, work: Path) -> list[str]:
    failures: list[str] = []

    result = verify_ingress(source, origin=Origin.SCAN, settings=settings)
    if result.media.name != "webp-animated" or result.media.kind is not Kind.GIF:
        failures.append(f"the gate called it {result.media.name}, kind {result.media.kind}")
        return failures
    print(f"ok   gate            {result.media.name}")

    await verify_decodable(result, settings=settings)
    print("ok   decodable")

    animation = await webp.inspect(source, settings=settings)
    if animation.frames < 2:
        failures.append(f"webpinfo reported {animation.frames} frame(s) in an animation")
    print(
        f"ok   webpinfo        {animation.width}x{animation.height}, "
        f"{animation.frames} frames, {animation.duration_ms} ms"
    )

    frames = await webp.dump_frames(source, work / "frames", settings=settings, animation=animation)
    if len(frames) != animation.frames:
        failures.append(
            f"anim_dump wrote {len(frames)} frames, webpinfo counted {animation.frames}"
        )
    print(f"ok   anim_dump       {len(frames)} frames")

    built = work / "readable.mp4"
    await ffmpeg.run(webp.encode_args(work / "frames", built, fps=animation.fps, settings=settings))
    if not built.is_file() or built.stat().st_size == 0:
        failures.append("the encode produced nothing")
        return failures

    probed = ffmpeg.parse_probe(await ffmpeg.run_json(ffmpeg.probe_args(built, settings=settings)))
    if not probed.width or not probed.height:
        failures.append("the copy has no picture in it")
    print(f"ok   readable copy   {probed.width}x{probed.height} {probed.vcodec}")

    return failures


async def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(f"usage: {sys.argv[0]} <corpus-directory>")
    corpus = Path(sys.argv[1])
    source = corpus / "accepted_animated.webp"
    if not source.is_file():
        raise SystemExit(f"no animated WebP fixture at {source}")

    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        settings = Settings(data_dir=work / "data", cache_dir=work / "cache")
        staged = work / source.name
        staged.write_bytes(source.read_bytes())
        failures = await check(staged, settings, work)

    if failures:
        print("\nFAILED:")
        for failure in failures:
            print(f"  {failure}")
        raise SystemExit(1)
    print("\nanimated WebP: ok")


if __name__ == "__main__":
    asyncio.run(main())
