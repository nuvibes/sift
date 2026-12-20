/* The flash that says a picture was taken or copied (`sift-shutter` in `app.css`). */

export type Box = Pick<DOMRectReadOnly, 'left' | 'top' | 'width' | 'height'>;

/** Over the area given, or the whole screen for null, inside whatever fills the screen. */
export function shutter(area: Box | null): void {
	if (typeof document === 'undefined') return;
	const veil = document.createElement('div');
	veil.className = 'sift-shutter';
	veil.setAttribute('aria-hidden', 'true');
	if (area !== null) {
		veil.style.inset = 'auto';
		veil.style.left = `${area.left}px`;
		veil.style.top = `${area.top}px`;
		veil.style.width = `${area.width}px`;
		veil.style.height = `${area.height}px`;
	}
	veil.addEventListener('animationend', () => veil.remove(), { once: true });
	setTimeout(() => veil.remove(), 1000);
	(document.fullscreenElement ?? document.body).append(veil);
}
