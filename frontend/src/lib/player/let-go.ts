/*
 * A video element taken off the page keeps its source, its buffer and its connection until it is
 * collected, which may be never while anything still refers to it. A browser opens only a few
 * connections to one host, so a few such elements still streaming leave the rest of the app
 * waiting for a place. Every `<video>` the app draws carries `{@attach letGo}`.
 */

/** Drop the element's source and load nothing, which stops it and closes the stream it read. */
export function releaseVideo(element: HTMLVideoElement): void {
	element.removeAttribute('src');
	element.load();
}

/** An attachment: the element is released the moment it leaves the page. */
export function letGo(element: HTMLVideoElement): () => void {
	return () => releaseVideo(element);
}
