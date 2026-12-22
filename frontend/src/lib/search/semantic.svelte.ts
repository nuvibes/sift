/*
 * Search by meaning, for the settings pane and the search box; every field is the server's answer.
 */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

/** The consent gate, as recognition's (`$lib/people/faces.svelte`). */
export const SEMANTIC_ENABLED_KEY = 'semantic.enabled';

export const SEMANTIC_DEVICE_KEY = 'semantic.device';

export type SemanticStatus = components['schemas']['SemanticStatus'];

interface JobStarted {
	job_id: string;
}

export type IndexRemoved = components['schemas']['IndexRemoved'];

export function semanticStatus(): Promise<SemanticStatus> {
	return api.get<SemanticStatus>('/semantic/status');
}

/** `again` re-downloads files already on disk: the repair for a model Sift refuses to load. */
export function fetchSemanticModels(again = false): Promise<JobStarted> {
	return api.post<JobStarted>('/semantic/models/fetch', again ? { query: { again: true } } : {});
}

export function removeSemanticIndex(): Promise<IndexRemoved> {
	return api.del<IndexRemoved>('/semantic/index');
}

export type SemanticSwitch = components['schemas']['SemanticSwitch'];
export type SwitchStarted = components['schemas']['SwitchStarted'];

/** The files the switch waits for, a page at a time, of those this user may see. */
export function semanticHeldBack(
	limit: number,
	offset: number
): Promise<components['schemas']['HeldBackFiles']> {
	return api.get('/semantic/switch/held-back', { query: { limit, offset } });
}

/** The switch-over's three presses: begin, switch now, and stop and delete. */
export function startSemanticSwitch(): Promise<SwitchStarted> {
	return api.post<SwitchStarted>('/semantic/switch');
}

export function switchSemanticNow(): Promise<SwitchStarted> {
	return api.post<SwitchStarted>('/semantic/switch/now');
}

export function stopSemanticSwitch(): Promise<SwitchStarted> {
	return api.del<SwitchStarted>('/semantic/switch');
}

/*
 * Constants: a reader filtered by a job type that does not exist returns nothing, like a finished
 * job.
 */
export const FETCHING_MODELS = 'semantic_fetch_models';

export type SimilarItem = components['schemas']['SimilarItem'];

export type SimilarPage = components['schemas']['SimilarPage'];

export function findSimilar(assetId: string, signal?: AbortSignal): Promise<SimilarPage> {
	return api.get<SimilarPage>(`/assets/${encodeURIComponent(assetId)}/similar`, { signal });
}

export type SemanticCoverage = components['schemas']['SemanticCoverage'];

/** Two counts scoped to whoever asks. */
export function semanticCoverage(): Promise<SemanticCoverage> {
	return api.get<SemanticCoverage>('/semantic/coverage');
}

export type SemanticAvailable = components['schemas']['SemanticAvailable'];

/** Ask for the word model ahead of the first search by look; nothing waits on it or says it. */
export function prepareByLook(): void {
	api.post('/semantic/prepare').catch(() => undefined);
}

/** A courtesy, not a permission. */
export function semanticAvailable(): Promise<SemanticAvailable> {
	return api.get<SemanticAvailable>('/semantic/available');
}
