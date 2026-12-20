/* What is on the clipboard, read for a page that cannot read it itself. */

import { clipboard } from 'electron';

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
