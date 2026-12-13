/*
 * A file's picture never arrives under jsdom: an image is never decoded and a video never plays.
 * The panel under the picture waits for it (`FileBand.step`, capped at `PANEL_WAIT_MS`), so a test
 * that does not say the picture is up waits out the whole cap in real time. This says it, the way a
 * browser would: a still's `load` with its size, a clip's `playing`.
 */

/** Tell the view on `host` that its picture is on screen. Whether there was one to tell about. */
export function pictureUp(host: ParentNode): boolean {
	const still = host.querySelector<HTMLImageElement>('.stage img');
	if (still) {
		Object.defineProperty(still, 'naturalWidth', { configurable: true, value: 1920 });
		Object.defineProperty(still, 'naturalHeight', { configurable: true, value: 1080 });
		still.dispatchEvent(new Event('load'));
		return true;
	}
	const clip = host.querySelector<HTMLVideoElement>('.stage video');
	if (!clip) return false;
	clip.dispatchEvent(new Event('playing'));
	return true;
}
