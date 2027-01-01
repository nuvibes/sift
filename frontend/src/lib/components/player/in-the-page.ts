// SPDX-License-Identifier: AGPL-3.0-or-later
export function inThePage(bar: HTMLElement): () => void {
	const content = bar.closest('.shell')?.querySelector<HTMLElement>(':scope > .content');
	if (!content) return () => {};
	const measure = () => {
		const box = content.getBoundingClientRect();
		bar.style.setProperty('--frame-x', `${box.left}px`);
		bar.style.setProperty('--frame-w', `${box.width}px`);
	};
	measure();
	const watcher = new ResizeObserver(measure);
	watcher.observe(content);
	return () => {
		watcher.disconnect();
		bar.style.removeProperty('--frame-x');
		bar.style.removeProperty('--frame-w');
	};
}
