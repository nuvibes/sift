/* A picture of a window's contents, whole or one area of it. */

import type { NativeImage, Rectangle } from 'electron';

/** The one method of a window's contents a capture needs, named so a test can hand in its own. */
export interface Capturable {
	capturePage(rect?: Rectangle): Promise<NativeImage>;
	getZoomFactor(): number;
}

/** The area asked for, in the units `capturePage` takes, or undefined for the whole window:
 * anything but four finite numbers with some size is the whole window. */
export function captureRect(area: unknown, zoom: number): Rectangle | undefined {
	if (typeof area !== 'object' || area === null) return undefined;
	const { x, y, width, height } = area as Record<string, unknown>;
	const numbers = [x, y, width, height];
	if (!numbers.every((one) => typeof one === 'number' && Number.isFinite(one))) return undefined;
	const scale = Number.isFinite(zoom) && zoom > 0 ? zoom : 1;
	const left = Math.max(0, Math.floor((x as number) * scale));
	const top = Math.max(0, Math.floor((y as number) * scale));
	const right = Math.ceil(((x as number) + (width as number)) * scale);
	const bottom = Math.ceil(((y as number) + (height as number)) * scale);
	if (right <= left || bottom <= top) return undefined;
	return { x: left, y: top, width: right - left, height: bottom - top };
}

/** The window's pixels as a PNG, or null where the capture came back empty or failed. */
export async function captureWindow(
	contents: Capturable,
	area: unknown
): Promise<Uint8Array | null> {
	try {
		const rect = captureRect(area, contents.getZoomFactor());
		const image =
			rect === undefined ? await contents.capturePage() : await contents.capturePage(rect);
		/* An empty image still encodes, to a file that does not open. */
		if (image.isEmpty()) return null;
		return new Uint8Array(image.toPNG());
	} catch {
		return null;
	}
}
