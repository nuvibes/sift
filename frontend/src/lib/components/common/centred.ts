/* A page's empty state stands in the middle of the box that scrolls it, not under whatever
   heads the page: the room is measured, since no stylesheet knows how far down it starts. */
import { scrollParent } from '$lib/grid/cards.svelte';

/** What every box between it and the one that scrolls keeps under its content. */
function paddingUnder(node: HTMLElement, box: HTMLElement): number {
	let sum = 0;
	for (let one = node.parentElement; one && one !== box; one = one.parentElement)
		sum += Number.parseFloat(getComputedStyle(one).paddingBlockEnd) || 0;
	return sum;
}

/** Sets `--empty-room` (the height to fill) and `--empty-foot` (what balances the head above). */
export function centred(node: HTMLElement): () => void {
	const host = scrollParent(node);
	const box = host === document.documentElement ? null : host;
	let frame = 0;

	function measure(): void {
		const room = box ? box.clientHeight : window.innerHeight;
		const top = box ? box.getBoundingClientRect().top : 0;
		const above = Math.max(0, node.getBoundingClientRect().top - top + (box?.scrollTop ?? 0));
		const inset = box ? paddingUnder(node, box) : 0;
		const left = Math.max(0, room - above - inset);
		node.style.setProperty('--empty-room', `${left}px`);
		// Balanced against what stands above, so the middle is the box's and not the remainder's.
		const head = Number.parseFloat(getComputedStyle(node).paddingBlockStart) || 0;
		const parts = [...node.children].map((part) => part.getBoundingClientRect());
		const tall = parts.length ? parts[parts.length - 1].bottom - parts[0].top : 0;
		const wanted = Math.max(0, above - inset + head);
		// Where the page's head leaves no room for that, the middle of what is left.
		const foot = wanted <= left - head - tall ? wanted : head;
		node.style.setProperty('--empty-foot', `${foot}px`);
	}

	function soon(): void {
		cancelAnimationFrame(frame);
		frame = requestAnimationFrame(measure);
	}

	measure();
	const watch = new ResizeObserver(soon);
	watch.observe(box ?? document.documentElement);
	if (node.parentElement) watch.observe(node.parentElement);
	return () => {
		cancelAnimationFrame(frame);
		watch.disconnect();
	};
}
