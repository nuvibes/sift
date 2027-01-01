// quirk: A page served over plain http has no navigator.clipboard, but execCommand still copies

import { bridge } from '$lib/bridge';
import { stampForAFileName } from '$lib/shell/when';

export async function copyText(text: string): Promise<boolean> {
	if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
		try {
			await navigator.clipboard.writeText(text);
			return true;
		} catch {
			// quirk: navigator.clipboard can be there and still refuse a write that execCommand makes
		}
	}
	return legacyCopy(text);
}

function legacyCopy(text: string): boolean {
	if (typeof document === 'undefined') return false;
	const holder = document.createElement('textarea');
	holder.value = text;
	holder.setAttribute('readonly', '');
	holder.style.position = 'fixed';
	holder.style.top = '-1000px';
	holder.style.opacity = '0';
	const had = document.activeElement;
	document.body.appendChild(holder);
	try {
		holder.select();
		holder.setSelectionRange(0, text.length);
		return document.execCommand('copy');
	} catch {
		return false;
	} finally {
		holder.remove();
		if (had instanceof HTMLElement && had.isConnected) had.focus({ preventScroll: true });
	}
}

export function canCopyPicture(): boolean {
	return bridge.canWriteClipboard() || browserCopiesPictures();
}

function browserCopiesPictures(): boolean {
	return (
		typeof window !== 'undefined' &&
		window.isSecureContext === true &&
		typeof ClipboardItem !== 'undefined' &&
		typeof navigator !== 'undefined' &&
		typeof navigator.clipboard?.write === 'function'
	);
}

// quirk: A browser puts only PNG pictures on the clipboard
export async function copyPicture(picture: Blob): Promise<boolean> {
	const png = await asPng(picture);
	if (png === null) return false;
	if (bridge.canWriteClipboard()) return bridge.writeClipboard(png);
	if (!browserCopiesPictures()) return false;
	try {
		await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })]);
		return true;
	} catch {
		return false;
	}
}

async function asPng(picture: Blob): Promise<Blob | null> {
	if (picture.type === 'image/png') return picture;
	if (typeof createImageBitmap !== 'function' || typeof document === 'undefined') return null;
	try {
		const bitmap = await createImageBitmap(picture);
		const canvas = document.createElement('canvas');
		canvas.width = bitmap.width;
		canvas.height = bitmap.height;
		const context = canvas.getContext('2d');
		if (context === null) return null;
		context.drawImage(bitmap, 0, 0);
		bitmap.close();
		return await new Promise<Blob | null>((settle) => canvas.toBlob(settle, 'image/png'));
	} catch {
		return null;
	}
}

export function canReadClipboard(): boolean {
	if (bridge.canReadClipboard()) return true;
	return (
		typeof window !== 'undefined' &&
		window.isSecureContext === true &&
		typeof navigator !== 'undefined' &&
		typeof navigator.clipboard?.read === 'function'
	);
}

export interface Pasted {
	text: string;
	file: File | null;
}

function bitmapName(when: Date): string {
	return `Pasted ${stampForAFileName(when)}.png`;
}

export async function readClipboard(): Promise<Pasted> {
	const native = await bridge.readClipboard();
	if (native !== null) {
		return {
			text: native.text,
			file: native.image === null ? null : fileFromDataUrl(native.image)
		};
	}
	return browserClipboard();
}

async function browserClipboard(): Promise<Pasted> {
	if (!canReadClipboard()) return { text: '', file: null };
	try {
		const items = await navigator.clipboard.read();
		let text = '';
		for (const item of items) {
			const imageType = item.types.find((type) => type.startsWith('image/'));
			if (imageType !== undefined) {
				const blob = await item.getType(imageType);
				return { text: '', file: named(blob) };
			}
			if (item.types.includes('text/plain'))
				text = (await (await item.getType('text/plain')).text()).trim();
		}
		return { text, file: null };
	} catch {
		return { text: '', file: null };
	}
}

// quirk: A content policy that limits connections refuses a fetch of a data URL too
function fileFromDataUrl(dataUrl: string): File | null {
	try {
		const comma = dataUrl.indexOf(',');
		if (comma === -1) return null;
		const header = dataUrl.slice(0, comma);
		if (!header.endsWith(';base64')) return null;
		const type = header.slice('data:'.length, -';base64'.length) || 'image/png';
		const binary = atob(dataUrl.slice(comma + 1));
		const bytes = new Uint8Array(binary.length);
		for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
		return named(new Blob([bytes], { type }));
	} catch {
		return null;
	}
}

function named(blob: Blob): File {
	return new File([blob], bitmapName(new Date()), { type: blob.type || 'image/png' });
}
