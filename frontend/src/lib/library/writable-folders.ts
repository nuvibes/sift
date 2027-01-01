// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

type FolderView = components['schemas']['FolderView'];

export async function writableFolders(
	tell: (folders: FolderView[]) => void
): Promise<{ heard: Promise<void> }> {
	const read = async (wait: boolean) => {
		const query = wait ? { writable: true } : { writable: true, wait: false };
		const body = await api.get<components['schemas']['FoldersView']>('/library/folders', { query });
		return body?.folders ?? [];
	};
	const listed = await read(false);
	const say = (folders: FolderView[]) => tell(folders.filter((one) => one.writable !== false));
	say(listed);
	if (!listed.some((one) => one.writable === null)) return { heard: Promise.resolve() };
	return { heard: read(true).then(say, () => undefined) };
}
