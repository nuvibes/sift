// quirk: jsdom never decodes an image or plays a video, so neither load nor playing fires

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
