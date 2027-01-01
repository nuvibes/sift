import { asked, type PageAsk } from '$lib/grid/anchor';
import { api, type ApiPath } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type Evidence = 'face_group' | 'name_only' | 'filenames' | 'username_folder' | 'by_hand';

export type Proposal = components['schemas']['ProposalView'];

type ProposalPage = components['schemas']['ProposalList'];

type Confirmed = components['schemas']['ConfirmedView'];

export const SUGGESTIONS_PER_PAGE = 50;

export async function suggestions(
	page: PageAsk = { limit: SUGGESTIONS_PER_PAGE, offset: 0 }
): Promise<ProposalPage> {
	return api.get<ProposalPage>('/suggestions', { query: asked(page) });
}

export async function confirmSuggestion(id: string, skip: string[] = []): Promise<Confirmed> {
	return api.post<Confirmed>(`/suggestions/${encodeURIComponent(id)}/confirm`, { body: { skip } });
}

export type OddFiles = components['schemas']['OddFiles'];

export async function oddFiles(id: string, offset: number): Promise<OddFiles> {
	const path = `/suggestions/${encodeURIComponent(id)}/odd` as ApiPath;
	return api.get<OddFiles>(path, { query: { offset } });
}

export type SetAside = components['schemas']['FolderSetAside'];

export async function rejectSuggestion(id: string): Promise<SetAside> {
	return api.post<SetAside>(`/suggestions/${encodeURIComponent(id)}/reject`, {});
}

export async function sayWhoAFolderIs(
	folderId: string,
	name: string,
	kind: 'person' | 'site' = 'person'
): Promise<Confirmed> {
	return api.post<Confirmed>(`/suggestions/folder/${encodeURIComponent(folderId)}`, {
		body: { name, kind }
	});
}

export type Filed = components['schemas']['FiledView'];

export async function filedWithoutAsking(): Promise<Filed[]> {
	const answer = await api.get<components['schemas']['FiledList']>('/suggestions/filed');
	return answer.filed;
}

export type FilenameGroup = components['schemas']['FilenameGroupView'];

export type FiledFromName = components['schemas']['FiledFromNameView'];

export async function filingsFromFilenames(
	query: PageAsk
): Promise<{ groups: FilenameGroup[]; total: number; offset: number }> {
	const answer = await api.get<components['schemas']['FilenameFilingList']>(
		'/suggestions/filenames',
		{ query: asked(query) }
	);
	return { groups: answer.groups, total: answer.total, offset: answer.offset };
}

export type FolderTakenBack = components['schemas']['FolderTakenBack'];

export async function takeBackFolder(folderId: string, personId: string): Promise<FolderTakenBack> {
	const path =
		`/suggestions/filed/${encodeURIComponent(folderId)}/people/${encodeURIComponent(personId)}/undo` as ApiPath;
	return api.post<FolderTakenBack>(path, {});
}

export async function takeBackUsername(
	usernameId: string
): Promise<{ files: number; decision_id: string }> {
	return api.post<components['schemas']['UsernameTakenBack']>(
		`/suggestions/filenames/${encodeURIComponent(usernameId)}/undo`,
		{}
	);
}

export type OthersPerson = components['schemas']['OthersPersonView'];

export type OthersFolder = components['schemas']['OthersFolderView'];

export async function showingOthers(): Promise<OthersPerson[]> {
	const answer = await api.get<components['schemas']['ShowingOthersList']>(
		'/suggestions/showing-others'
	);
	return answer.people;
}

export async function answerShowingOthers(
	personId: string,
	answer: 'yes' | 'no',
	folderId: string | null
): Promise<components['schemas']['ShowingOthersAnswered']> {
	const path = `/suggestions/showing-others/${encodeURIComponent(personId)}` as ApiPath;
	return api.post<components['schemas']['ShowingOthersAnswered']>(path, {
		body: { answer, folder_id: folderId }
	});
}
