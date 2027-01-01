import { getContext, setContext } from 'svelte';

export const OFFER_SHORT = 2;
export const GLYPHS_ALONE = 3;

const ALONE = Symbol('glyphs alone');

export function giveGlyphsAlone(read: () => boolean): void {
	setContext(ALONE, read);
}

export function glyphsAlone(): (() => boolean) | undefined {
	return getContext<(() => boolean) | undefined>(ALONE);
}

export function givesWay(
	node: HTMLElement,
	tell: (step: number) => void,
	last: number = GLYPHS_ALONE
): () => void {
	const cut = (box: Element): boolean => box.scrollWidth > box.clientWidth;
	const short = (): boolean => cut(node) || (last < GLYPHS_ALONE && [...node.children].some(cut));
	const wear = (step: number): void => node.setAttribute('data-gives-way', String(step));

	function fit(): void {
		let step = 0;
		wear(step);
		while (step < last && short()) wear((step += 1));
		tell(step);
	}

	fit();
	const changed = new MutationObserver(fit);
	changed.observe(node, { childList: true, characterData: true, subtree: true });
	const sized = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(fit);
	sized?.observe(node);
	if (node.offsetParent) sized?.observe(node.offsetParent);
	return () => {
		changed.disconnect();
		sized?.disconnect();
		wear(0);
		tell(0);
	};
}
