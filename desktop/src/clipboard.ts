/* What is on the clipboard, read for a page that cannot read it itself. */

import { clipboard, nativeImage } from 'electron';

/** What was on the clipboard, in the two shapes Sift can take in. */
export interface ClipboardContents {
	/** A link, or empty. Trimmed here so the page does not have to decide what blank means. */
	text: string;
	/** A picture, as a data URL, or null. PNG because that is what a screenshot is. */
	image: string | null;
}

/* Read in the MAIN process: the browser's clipboard read needs a secure context, which Sift over
 * plain http on a LAN lacks, so this is how Paste works there. */
export function readClipboard(): ClipboardContents {
	const image = clipboard.readImage();
	return {
		text: clipboard.readText().trim(),
		/* An empty NativeImage still answers a data URL of nothing. */
		image: image.isEmpty() ? null : image.toDataURL()
	};
}

/** The largest picture taken: a whole window at 8K is about 130 MB raw, far less as PNG. */
export const LARGEST_PICTURE_BYTES = 64 * 1024 * 1024;

/** Put a PNG or JPEG on the clipboard as a picture; false for anything that does not decode. */
export function writeClipboardPicture(bytes: unknown): boolean {
	if (!(bytes instanceof Uint8Array) || bytes.byteLength === 0) return false;
	if (bytes.byteLength > LARGEST_PICTURE_BYTES) return false;
	const image = nativeImage.createFromBuffer(Buffer.from(bytes));
	if (image.isEmpty()) return false;
	clipboard.writeImage(image);
	return true;
}
