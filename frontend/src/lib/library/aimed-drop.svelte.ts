import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { toasts } from '$lib/shell/toasts.svelte';

export type AimedAt = NonNullable<components['schemas']['SubmitDownloadRequest']['aimed_kind']>;

export async function fetchOnto(
	url: string,
	kind: AimedAt,
	id: string | null,
	where: string
): Promise<void> {
	try {
		await api.post('/downloads', {
			body: { url, aimed_kind: kind, aimed_id: id }
		});
		toasts.show(`Sift will add the download to ${where}`, { icon: 'download' });
	} catch (error) {
		toasts.show("Sift couldn't queue the link", { tone: 'error', failure: error });
	}
}

export function dropOffer(kind: AimedAt, named?: string): string {
	const lead = named ? `Drop to add to ${named}` : 'Drop to add';
	if (kind !== 'site') return lead;
	return `${lead}. Sift also keeps the Site the link came from`;
}
