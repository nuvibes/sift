import { api, type ApiPath } from '$lib/api/client';
import { announceRefusal, overFiles, type Files, type FilesWritten } from '$lib/library/bulk';
import type { components } from '$lib/api/schema';

export type Pinnable = 'people' | 'sites' | 'collections' | 'tags' | 'photo-sets' | 'songs';

type SettlePin = (id: string, pinned: boolean) => void;

async function setPinned(kind: Pinnable, id: string, pinned: boolean): Promise<boolean> {
	const held = await api.put<components['schemas']['PinView']>(`/${kind}/${id}/pin` as ApiPath, {
		body: { pinned }
	});
	return held.pinned;
}

export async function setFilePinned(
	id: string,
	pinned: boolean
): Promise<components['schemas']['AssetOpinion']> {
	return await api.put<components['schemas']['AssetOpinion']>(`/assets/${id}/pin` as ApiPath, {
		body: { pinned }
	});
}

export async function setFilesPinned(files: Files, pinned: boolean): Promise<FilesWritten> {
	return await overFiles(files, (asked) =>
		api.post<FilesWritten>('/assets/pin', { body: { ...asked, pinned } })
	);
}

export async function pinAll(
	kind: Pinnable,
	ids: string[],
	pinned: boolean,
	settle: SettlePin
): Promise<boolean> {
	for (const id of ids) settle(id, pinned);
	try {
		for (const id of ids) settle(id, await setPinned(kind, id, pinned));
		return true;
	} catch (caught) {
		for (const id of ids) settle(id, !pinned);
		announceRefusal(caught);
		return false;
	}
}

export function allPinned(pinnedOf: (boolean | undefined)[]): boolean {
	return pinnedOf.length > 0 && pinnedOf.every(Boolean);
}
