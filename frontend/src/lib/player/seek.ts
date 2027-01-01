// quirk: A browser drops the seek under way each time currentTime is set, so a steady drag paints nothing

const waiting = new WeakMap<HTMLMediaElement, number>();
const watched = new WeakSet<HTMLMediaElement>();

function land(video: HTMLMediaElement): void {
	const next = waiting.get(video);
	waiting.delete(video);
	if (next !== undefined) video.currentTime = next;
}

function watch(video: HTMLMediaElement): void {
	if (watched.has(video)) return;
	watched.add(video);
	video.addEventListener('seeked', () => land(video));
	video.addEventListener('emptied', () => waiting.delete(video));
}

export function seekTo(video: HTMLMediaElement, seconds: number): void {
	watch(video);
	if (video.seeking) {
		waiting.set(video, seconds);
		return;
	}
	waiting.delete(video);
	video.currentTime = seconds;
}

export function dropWaitingSeek(video: HTMLMediaElement): void {
	waiting.delete(video);
}
