import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

type Options = components['schemas']['OrganizeOptions'];

export type OrganizeAsk = { id: string; read: Promise<Options | null> };

export function askOrganize(assetId: string): OrganizeAsk {
	const read = (async () => {
		try {
			return await api.get<Options>(`/assets/${assetId}/organize`);
		} catch {
			return null;
		}
	})();
	return { id: assetId, read };
}

export type FileCopy = components['schemas']['OrganizeCopy'];

export async function copiesOf(assetId: string): Promise<FileCopy[]> {
	const options = await api.get<components['schemas']['OrganizeOptions']>(
		`/assets/${encodeURIComponent(assetId)}/organize`
	);
	return options.copies;
}

export function partsOf(path: string): { name: string; folder: string } {
	const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
	return { name: path.slice(cut + 1), folder: cut > 0 ? path.slice(0, cut) : path };
}
