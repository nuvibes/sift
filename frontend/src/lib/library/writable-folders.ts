// SPDX-License-Identifier: AGPL-3.0-or-later
/* The folders Sift may write in, for a chooser of where files go. */
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

type FolderView = components['schemas']['FolderView'];

/** Hand `tell` the folders as soon as they are listed, and again once every share has said whether
 * Sift may write in it, which can take seconds: until then its folders are among them. Settles at
 * the list; `heard` settles after the shares, whether they answered or not. */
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
	// Not heard, they stay listed: a write is still refused in a sentence.
	return { heard: read(true).then(say, () => undefined) };
}
