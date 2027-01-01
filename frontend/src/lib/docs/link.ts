import { copyText } from '$lib/shell/clipboard';
import { toasts } from '$lib/shell/toasts.svelte';

export function sectionAddress(page: string, anchor: string, origin: string): string {
	return new URL(`${page}#doc-${anchor}`, origin).href;
}

export async function copySectionLink(address: string): Promise<boolean> {
	const landed = await copyText(address);
	if (landed) toasts.show('Link copied');
	else toasts.show("Sift couldn't copy that link", { tone: 'error' });
	return landed;
}
