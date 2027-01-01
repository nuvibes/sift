// quirk: A video element taken off the page keeps its connection open until it is collected

export function releaseVideo(element: HTMLVideoElement): void {
	element.removeAttribute('src');
	element.load();
}

export function letGo(element: HTMLVideoElement): () => void {
	return () => releaseVideo(element);
}
