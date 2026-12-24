/* Where the second column of a settings page starts, when the page is wide enough for two. */

/** Attach to a page whose stylesheet flows its groups down two columns (`SettingsPane`).
 *
 * The browser would even the columns out again at every fold and every row that comes and goes,
 * moving a group out from under the pointer; the start chosen here holds from the first press. */
export function fillColumns(page: HTMLElement): () => void {
	let start: HTMLElement | null = null;
	let pressed = false;
	let section = page.dataset.section;
	let asked = 0;

	function mark(next: HTMLElement | null, ruled = false): void {
		if (start !== next) start?.removeAttribute('data-column-start');
		start = next;
		start?.setAttribute('data-column-start', ruled ? 'ruled' : 'plain');
	}

	function choose(): void {
		if (page.offsetHeight === 0) return;
		// One element draws every section in turn: a press on the last one holds nothing here.
		if (section !== page.dataset.section) pressed = false;
		section = page.dataset.section;
		page.removeAttribute('data-one-column');
		const { columnCount, columnGap } = getComputedStyle(page);
		if (columnCount === '2' && pressed && start?.isConnected) return;
		mark(null);
		if (columnCount !== '2') return;

		const across = [...page.querySelectorAll<HTMLElement>(ACROSS)].filter(
			(one) => getComputedStyle(one).columnSpan === 'all'
		);
		const heads = [
			...page.querySelectorAll<HTMLElement>('.section-heading:has(h2):not(.band)')
		].filter((one) => one.offsetHeight > 0 && !across.some((wide) => wide.contains(one)));

		// Measured as one column at a column's width, where a place down the page is a height.
		page.style.inlineSize = `${(page.clientWidth - parseFloat(columnGap)) / 2}px`;
		page.style.columnCount = 'auto';
		const topOf = (one: HTMLElement) => one.getBoundingClientRect().top;
		const last = heads.at(-1);
		const before = across.filter((one) => heads[0] && follows(one, heads[0]));
		const after = across.find((one) => last && follows(last, one));
		const from = Math.max(topOf(page), ...before.map((one) => one.getBoundingClientRect().bottom));
		const to = after ? topOf(after) : page.getBoundingClientRect().bottom;
		// The first column opens under a rule only below something that stands across.
		const ruled = before.some((one) => one.matches('.across-columns'));
		const places = heads
			.filter((one) => topOf(one) - from > MIN_COLUMN)
			.map((one) => {
				const left = endBefore(one) - from;
				// A column that opens with no rule is measured without the one drawn here.
				const right = to - topOf(ruled ? one : one.querySelector('h2')!);
				return { one, taller: Math.max(left, right), short: right - left > MAX_SHORT };
			})
			.sort((a, b) => a.taller - b.taller);
		const best = places.find((place) => !place.short) ?? places[0];
		page.style.removeProperty('inline-size');
		page.style.removeProperty('column-count');

		mark(best?.one ?? null, ruled);
		// Rows with no second group to start a column at; a page still loading says nothing yet.
		page.toggleAttribute('data-one-column', !best && page.querySelector('.ruled-row') !== null);
	}

	const soon = () => {
		cancelAnimationFrame(asked);
		asked = requestAnimationFrame(choose);
	};
	const press = () => (pressed = true);

	const sizes = new ResizeObserver(soon);
	sizes.observe(page);
	page.addEventListener('pointerdown', press);
	page.addEventListener('keydown', press);
	return () => {
		cancelAnimationFrame(asked);
		sizes.disconnect();
		page.removeEventListener('pointerdown', press);
		page.removeEventListener('keydown', press);
	};
}

/** What may stand across both columns; the stylesheet says which do. */
const ACROSS = '.settings-title, .held-note, .across-columns, .lede';

/** The least that is a column: more than the gap a page's first heading stands below its title. */
const MIN_COLUMN = 48;

/** The most the first column may end before the second does: the longer column stands first. */
export const MAX_SHORT = 48;

/** The foot of what a column ending before this heading holds; the gap under it is in neither. */
function endBefore(heading: HTMLElement): number {
	let at: Element = heading;
	do at = at.previousElementSibling ?? at.parentElement!;
	while (at.contains(heading) || at.getBoundingClientRect().height === 0);
	return at.getBoundingClientRect().bottom;
}

function follows(first: HTMLElement, then: HTMLElement): boolean {
	return (first.compareDocumentPosition(then) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
}
