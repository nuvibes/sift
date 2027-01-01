import type { FileFacts } from '$lib/player/facts';

export function words(node: Element | null | undefined): string {
	return (node?.textContent ?? '')
		.replace(/[\u{E000}-\u{F8FF}]/gu, ' ')
		.replace(/\s+/g, ' ')
		.trim();
}

export function reactiveProps<T extends object>(initial: T): T {
	const props = $state(initial);
	return props;
}

export function fileFacts(known: Partial<FileFacts> = {}): FileFacts {
	return {
		width: null,
		height: null,
		container: null,
		size_bytes: null,
		vcodec: null,
		acodec: null,
		fps: null,
		bit_depth: null,
		...known
	};
}
