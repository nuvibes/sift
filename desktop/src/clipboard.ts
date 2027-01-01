import { clipboard, nativeImage } from 'electron';

export interface ClipboardContents {
	text: string;
	image: string | null;
}

export function readClipboard(): ClipboardContents {
	const image = clipboard.readImage();
	return {
		text: clipboard.readText().trim(),
		image: image.isEmpty() ? null : image.toDataURL()
	};
}

export const LARGEST_PICTURE_BYTES = 64 * 1024 * 1024;

export function writeClipboardPicture(bytes: unknown): boolean {
	if (!(bytes instanceof Uint8Array) || bytes.byteLength === 0) return false;
	if (bytes.byteLength > LARGEST_PICTURE_BYTES) return false;
	const image = nativeImage.createFromBuffer(Buffer.from(bytes));
	if (image.isEmpty()) return false;
	clipboard.writeImage(image);
	return true;
}
