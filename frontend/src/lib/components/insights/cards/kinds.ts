import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type SessionPath = components['schemas']['SessionPath'];
export type KeepSheet = components['schemas']['KeepSheet'];
export type KeptList = components['schemas']['KeptList'];
type Created = components['schemas']['CollectionSummary'];

export function readSession(recapId: string): Promise<SessionPath> {
	return api.get<SessionPath>(`/insights/recaps/${encodeURIComponent(recapId)}/session`);
}

export function readKeep(recapId: string): Promise<KeepSheet> {
	return api.get<KeepSheet>(`/insights/recaps/${encodeURIComponent(recapId)}/keep`);
}

export async function keepAsCollections(
	lists: readonly KeptList[]
): Promise<{ id: string; name: string }[]> {
	const kept: { id: string; name: string }[] = [];
	for (const list of lists) {
		if (list.kept) continue;
		const made = await api.post<Created>('/collections', {
			body: { name: list.name }
		});
		await api.post(`/collections/${encodeURIComponent(made.id)}/items`, {
			body: { asset_ids: list.asset_ids, action: 'add' }
		});
		kept.push({ id: made.id, name: made.name });
	}
	return kept;
}
