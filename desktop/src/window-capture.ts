import type { NativeImage, Rectangle } from 'electron';

export interface Capturable {
	capturePage(rect?: Rectangle): Promise<NativeImage>;
	getZoomFactor(): number;
}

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

export async function captureWindow(
	contents: Capturable,
	area: unknown
): Promise<Uint8Array | null> {
	try {
		const rect = captureRect(area, contents.getZoomFactor());
		const image =
			rect === undefined ? await contents.capturePage() : await contents.capturePage(rect);
		if (image.isEmpty()) return null;
		return new Uint8Array(image.toPNG());
	} catch {
		return null;
	}
}
